# -*- coding: UTF-8 -*-
"""L3：Runner 的会话管理、同会话串行、协作式取消。"""

import asyncio
import tempfile
import unittest
from pathlib import Path

from mokoko.core.foundation.llm import (
    AssistantMessage,
    AssistantMessageChunk,
    Model,
    ScriptedModel,
)
from mokoko.core.foundation.llm import ToolCall as LLMToolCall
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.runner import AgentRunner, SessionBusyError
from mokoko.core.session import JsonFileCheckpointer, Session
from mokoko.core.single_agent import ReActAgent, RunControl
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from tests.support import FakeTool, run


class SlowScriptedModel(ScriptedModel):
    """带延迟、并统计最大并发的脚本模型。"""

    active = 0
    max_active = 0

    def __init__(self, responses, *, delay=0.05, started=None):
        super().__init__(responses)
        self.delay = delay
        self.started = started

    async def complete(self, messages, tools=None, **kwargs):
        type(self).active += 1
        type(self).max_active = max(type(self).max_active, type(self).active)
        if self.started is not None:
            self.started.set()
        try:
            await asyncio.sleep(self.delay)
            return await super().complete(messages, tools=tools, **kwargs)
        finally:
            type(self).active -= 1


class TestSessionLocking(unittest.TestCase):
    def setUp(self):
        SlowScriptedModel.active = 0
        SlowScriptedModel.max_active = 0

    def _runner(self, responses, *, delay=0.05):
        registry = ToolRegistry()
        agent = ReActAgent(
            SlowScriptedModel(responses, delay=delay),
            registry,
        )
        return AgentRunner(agent)

    def test_same_session_runs_serially(self):
        runner = self._runner([AssistantMessage(content="a"), AssistantMessage(content="b")])
        session = runner.create_session()

        async def both():
            return await asyncio.gather(
                runner.run("第一轮", session=session),
                runner.run("第二轮", session=session),
            )

        results = run(both())

        self.assertEqual([r.answer for r in results], ["a", "b"])
        self.assertEqual(SlowScriptedModel.max_active, 1)  # 没有并发

    def test_different_sessions_run_in_parallel(self):
        runner = self._runner([AssistantMessage(content="a"), AssistantMessage(content="b")])

        async def both():
            return await asyncio.gather(
                runner.run("A", session=runner.create_session()),
                runner.run("B", session=runner.create_session()),
            )

        run(both())

        self.assertEqual(SlowScriptedModel.max_active, 2)

    def test_wait_false_rejects_busy_session(self):
        runner = self._runner([AssistantMessage(content="a"), AssistantMessage(content="b")])
        session = runner.create_session()

        async def scenario():
            task = asyncio.create_task(runner.run("慢的", session=session))
            await asyncio.sleep(0.01)
            self.assertIn(session.get_session_id(), runner.busy_sessions)
            with self.assertRaises(SessionBusyError):
                await runner.run("快的", session=session, wait=False)
            return await task

        result = run(scenario())

        self.assertEqual(result.answer, "a")
        self.assertEqual(runner.busy_sessions, set())  # 结束后锁已释放


class TestCancellation(unittest.TestCase):
    def test_cancel_before_tool_execution(self):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        started = asyncio.Event()
        model = SlowScriptedModel([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="继续了"),
        ], delay=0.05, started=started)
        agent = ReActAgent(model, registry)
        runner = AgentRunner(agent)
        session = runner.create_session()

        async def scenario():
            task = asyncio.create_task(runner.run("写文件", session=session))
            await started.wait()
            self.assertTrue(runner.cancel(session.get_session_id(), "老板喊停"))
            return await task

        result = run(scenario())

        self.assertEqual(result.stop_reason, "cancelled")
        self.assertIn("老板喊停", result.error)
        self.assertEqual(tool.calls, 0)          # 工具没执行
        self.assertEqual(
            [message.role for message in session.get_messages()],
            ["system", "user", "assistant", "tool"],  # 补了"已取消"的 tool 消息
        )
        # 历史自洽，可以立刻开始下一轮
        self.assertIn("已取消", session.get_messages()[-1].content)

    def test_cancel_when_idle_returns_false(self):
        runner = AgentRunner(ReActAgent(ScriptedModel([AssistantMessage(content="hi")]),
                                        ToolRegistry()))
        session = runner.create_session()
        self.assertFalse(runner.cancel(session.get_session_id()))

    def test_cancelled_session_can_continue(self):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        started = asyncio.Event()
        model = SlowScriptedModel([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="下一轮正常"),
        ], delay=0.05, started=started)
        runner = AgentRunner(ReActAgent(model, registry))
        session = runner.create_session()

        async def scenario():
            task = asyncio.create_task(runner.run("第一轮", session=session))
            await started.wait()
            runner.cancel(session.get_session_id())
            await task
            return await runner.run("第二轮", session=session)

        result = run(scenario())

        self.assertEqual(result.stop_reason, "final")
        self.assertEqual(result.answer, "下一轮正常")


class TestRunnerSessions(unittest.TestCase):
    def test_load_session_from_checkpointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpointer = JsonFileCheckpointer(Path(tmp))
            agent = ReActAgent(ScriptedModel([AssistantMessage(content="hi")]), ToolRegistry())
            first = AgentRunner(agent, checkpointer=checkpointer)
            session = first.create_session("s1")
            run(first.run("你好", session=session))

            second = AgentRunner(agent, checkpointer=checkpointer)
            loaded = second.load_session("s1")

        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.get_session_id(), "s1")
        self.assertEqual([m.role for m in loaded.get_messages()], ["system", "user", "assistant"])

    def test_stream_through_runner(self):
        agent = ReActAgent(ScriptedModel([AssistantMessage(content="hi")]), ToolRegistry())
        runner = AgentRunner(agent)
        session = runner.create_session()

        async def collect():
            return [event async for event in runner.stream("你好", session=session)]

        events = run(collect())

        self.assertEqual(events[-1].type, "final")
        self.assertEqual(events[-1].payload["answer"], "hi")
        self.assertNotIn(session.get_session_id(), runner.busy_sessions)

    def test_resume_through_runner(self):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        agent = ReActAgent(
            ScriptedModel([
                AssistantMessage(tool_calls=[LLMToolCall(
                    id="c1", name="write_file", arguments={"file_path": "a.txt"},
                )]),
                AssistantMessage(content="写好了"),
            ]),
            registry,
            tool_hooks=[ToolPermissionHook(
                PermissionEngine({"write_file": PermissionDecision.ASK}),
                interrupt_on_ask=True,
            )],
        )
        runner = AgentRunner(agent)
        session = runner.create_session()
        first = run(runner.run("写文件", session=session))
        self.assertEqual(first.stop_reason, "interrupted")

        from mokoko.core.single_agent import InterruptAnswer

        result = run(runner.resume(session, [InterruptAnswer(
            tool_call_id="c1", approved=True,
        )]))

        self.assertEqual(result.stop_reason, "final")
        self.assertEqual(tool.calls, 1)


class ChunkModel(Model):
    """按块慢慢吐字，用来验证 chunk 粒度的取消。"""

    emitted = 0

    def __init__(self, total=5, delay=0.02):
        self.total = total
        self.delay = delay

    async def complete(self, messages, tools=None, **kwargs):
        return AssistantMessage(content="不应走到这里")

    async def stream(self, messages, tools=None, **kwargs):
        for index in range(self.total):
            await asyncio.sleep(self.delay)
            type(self).emitted += 1
            yield AssistantMessageChunk(content=f"块{index} ")


class TestStreamCancellation(unittest.TestCase):
    def test_chunk_level_cancel_stops_streaming(self):
        ChunkModel.emitted = 0
        runner = AgentRunner(ReActAgent(ChunkModel(total=5), ToolRegistry()))
        session = runner.create_session()

        async def scenario():
            events = []
            async for event in runner.stream("长回答", session=session):
                events.append(event)
                if len(events) == 1:
                    runner.cancel(session.get_session_id(), "够了")
            return events

        events = run(scenario())

        self.assertEqual(events[-1].type, "final")
        self.assertEqual(events[-1].payload["stop_reason"], "cancelled")
        self.assertIn("够了", events[-1].payload["error"])
        self.assertLess(ChunkModel.emitted, 5)   # 5 块没吐完就停了
        self.assertGreater(ChunkModel.emitted, 0)
        # 半截回答不入库，历史只有 system + user
        self.assertEqual([m.role for m in session.get_messages()], ["system", "user"])

    def test_cancel_after_model_returns_is_honored(self):
        control = RunControl()

        class CancelOnAnswer(Model):
            async def complete(self, messages, tools=None, **kwargs):
                control.cancel("老板喊停")
                return AssistantMessage(content="答完了")

        agent = ReActAgent(CancelOnAnswer(), ToolRegistry())
        result = run(agent.run("hi", control=control))

        self.assertEqual(result.stop_reason, "cancelled")
        self.assertEqual(result.answer, "答完了")
        self.assertIn("老板喊停", result.error)


if __name__ == "__main__":
    unittest.main()
