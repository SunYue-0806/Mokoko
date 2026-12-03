# -*- coding: UTF-8 -*-
"""中断信号测试（L1.1）：ASK 要能暂停，而不是被当成工具失败。"""

import json
import unittest

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel
from mokoko.core.foundation.llm import ToolCall as LLMToolCall
from mokoko.core.foundation.tool import (
    InterruptRequest,
    ToolCall,
    ToolExecutor,
    ToolInterrupt,
    ToolRegistry,
    pending_grants,
)
from mokoko.core.session import InMemoryCheckpointer, Session
from mokoko.core.single_agent import (
    INTERRUPTION_KEY,
    InterruptAnswer,
    InterruptionState,
    ReActAgent,
)
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from tests.support import FakeTool, run


def _ask_agent_tools(*, interrupt_on_ask=True, tool=None, approval_handler=None):
    tool = tool or FakeTool("write_file")
    registry = ToolRegistry()
    registry.register(tool)
    hook = ToolPermissionHook(
        PermissionEngine({"write_file": PermissionDecision.ASK}),
        approval_handler,
        interrupt_on_ask=interrupt_on_ask,
    )
    executor = ToolExecutor(registry, hooks=[hook])
    return tool, executor


CALL = ToolCall(id="c1", name="write_file", arguments={"file_path": "a.txt"})


class TestToolInterruptSignal(unittest.TestCase):
    def test_properties_are_serializable(self):
        interrupt = ToolInterrupt([InterruptRequest(
            tool_call_id="c1", tool_name="write_file",
            arguments={"file_path": "a.txt"}, reason="需要确认",
        )])

        self.assertEqual(interrupt.tool_names, ["write_file"])
        self.assertEqual(interrupt.tool_call_ids, ["c1"])
        self.assertEqual(
            interrupt.to_dict(),
            {"requests": [{
                "tool_call_id": "c1",
                "tool_name": "write_file",
                "arguments": {"file_path": "a.txt"},
                "reason": "需要确认",
            }]},
        )
        self.assertIn("write_file", str(interrupt))

    def test_ask_raises_instead_of_returning_failure(self):
        tool, executor = _ask_agent_tools()

        with self.assertRaises(ToolInterrupt) as ctx:
            run(executor.execute([CALL]))

        request = ctx.exception.requests[0]
        self.assertEqual(request.tool_call_id, "c1")
        self.assertEqual(request.tool_name, "write_file")
        self.assertEqual(request.arguments, {"file_path": "a.txt"})
        self.assertEqual(tool.calls, 0)  # 工具确实没执行

    def test_allow_still_runs(self):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        executor = ToolExecutor(registry, hooks=[ToolPermissionHook(
            PermissionEngine({"write_file": PermissionDecision.ALLOW}),
            interrupt_on_ask=True,
        )])

        results = run(executor.execute([CALL]))

        self.assertTrue(results[0].success)
        self.assertEqual(tool.calls, 1)

    def test_default_ask_still_denies(self):
        """不开启 interrupt 时保持旧行为：失败结果，不抛异常。"""
        tool, executor = _ask_agent_tools(interrupt_on_ask=False)

        results = run(executor.execute([CALL]))

        self.assertFalse(results[0].success)
        self.assertIn("需要用户审批", results[0].content)
        self.assertEqual(tool.calls, 0)

    def test_interrupt_wins_over_approval_handler(self):
        called = []

        async def approve(request):
            called.append(request)
            return True

        tool, executor = _ask_agent_tools(approval_handler=approve)

        with self.assertRaises(ToolInterrupt):
            run(executor.execute([CALL]))

        self.assertEqual(called, [])  # 中断模式下不调用审批回调
        self.assertEqual(tool.calls, 0)

    def test_auto_confirmed_session_does_not_interrupt(self):
        tool, executor = _ask_agent_tools()
        session = Session(session_id="s1")
        session.update_state({"permission_auto_confirm": {"write_file": True}})

        results = run(executor.execute([CALL], session=session))

        self.assertTrue(results[0].success)
        self.assertEqual(tool.calls, 1)

    def test_other_hook_errors_are_still_tool_failures(self):
        """普通异常仍按旧行为变成失败结果，只有中断穿透。"""
        class BrokenHook(ToolPermissionHook):
            async def before_tool_call(self, ctx):
                raise RuntimeError("boom")

        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        executor = ToolExecutor(registry, hooks=[BrokenHook(PermissionEngine({}))])

        results = run(executor.execute([CALL]))

        self.assertFalse(results[0].success)
        self.assertIn("工具 Hook 执行失败", results[0].content)
        self.assertEqual(tool.calls, 0)

    def test_tool_itself_can_interrupt(self):
        class InterruptingTool(FakeTool):
            async def invoke(self, inputs, **kwargs):
                raise ToolInterrupt([InterruptRequest(
                    tool_call_id="c1", tool_name=self.card.name, reason="危险命令",
                )])

        tool = InterruptingTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        executor = ToolExecutor(registry)  # 没有 Hook，中断来自工具本身

        with self.assertRaises(ToolInterrupt):
            run(executor.execute([CALL]))


class TestInterruptionState(unittest.TestCase):
    def test_roundtrip_keeps_tool_calls(self):
        state = InterruptionState(
            ai_message=AssistantMessage(
                content="",
                tool_calls=[LLMToolCall(
                    id="c1", name="write_file",
                    arguments={"file_path": "a.txt"},
                )],
            ),
            requests=[InterruptRequest(
                tool_call_id="c1", tool_name="write_file",
                arguments={"file_path": "a.txt"}, reason="需要确认",
            )],
            iteration=2,
            original_query="写文件",
            answers=[InterruptAnswer(tool_call_id="c1", approved=True, remember=True)],
        )

        payload = state.to_dict()
        json.dumps(payload)  # 必须能进 Session 快照

        restored = InterruptionState.from_dict(payload)
        self.assertEqual(restored.iteration, 2)
        self.assertEqual(restored.original_query, "写文件")
        self.assertEqual(restored.pending_tool_call_ids, ["c1"])
        self.assertEqual(restored.requests[0].arguments, {"file_path": "a.txt"})
        self.assertTrue(restored.answers[0].approved)
        self.assertTrue(restored.answers[0].remember)


class TestAgentInterruption(unittest.TestCase):
    def _build(self, *, interrupt_on_ask=True):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="call_1", name="write_file",
                arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="写好了"),
        ])
        hook = ToolPermissionHook(
            PermissionEngine({"write_file": PermissionDecision.ASK}),
            interrupt_on_ask=interrupt_on_ask,
        )
        agent = ReActAgent(model, registry, tool_hooks=[hook])
        return agent, tool, model

    def test_run_returns_interrupted(self):
        agent, tool, _ = self._build()
        session = Session()

        result = run(agent.run("写文件", session=session))

        self.assertEqual(result.stop_reason, "interrupted")
        self.assertEqual(result.steps, 1)
        self.assertEqual(tool.calls, 0)
        self.assertIsNotNone(result.interrupt)
        self.assertEqual(result.interrupt.iteration, 1)
        self.assertEqual(result.interrupt.original_query, "写文件")
        self.assertEqual(result.interrupt.pending_tool_call_ids, ["call_1"])

    def test_state_survives_checkpoint(self):
        agent, _, _ = self._build()
        checkpointer = InMemoryCheckpointer()
        session = Session(session_id="s1")
        session.attach_checkpointer(checkpointer)

        run(agent.run("写文件", session=session))

        self.assertTrue(session.get_state(INTERRUPTION_KEY))
        loaded = checkpointer.load("s1")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.get_state(INTERRUPTION_KEY)["iteration"], 1)

    def test_second_run_is_guarded(self):
        agent, _, model = self._build()
        session = Session()
        run(agent.run("写文件", session=session))

        with self.assertRaises(RuntimeError):
            run(agent.run("再来一次", session=session))

        self.assertEqual(len(model.calls), 1)  # 守卫在调用模型之前

    def test_stream_emits_interrupt_event(self):
        agent, _, _ = self._build()

        async def collect():
            return [event async for event in agent.stream("写文件")]

        events = run(collect())
        types = [event.type for event in events]
        self.assertIn("interrupt", types)
        self.assertNotIn("final", types)

    def test_result_is_json_serializable(self):
        agent, _, _ = self._build()
        result = run(agent.run("写文件", session=Session()))

        payload = json.loads(json.dumps(result.to_dict()))
        self.assertEqual(payload["stop_reason"], "interrupted")
        self.assertEqual(payload["interrupt"]["iteration"], 1)


class TestAgentResume(unittest.TestCase):
    def _build(self, responses):
        tools = {
            "write_file": FakeTool("write_file"),
            "edit_file": FakeTool("edit_file"),
        }
        registry = ToolRegistry()
        for tool in tools.values():
            registry.register(tool)
        hook = ToolPermissionHook(
            PermissionEngine({
                "write_file": PermissionDecision.ASK,
                "edit_file": PermissionDecision.ASK,
            }),
            interrupt_on_ask=True,
        )
        agent = ReActAgent(ScriptedModel(responses), registry, tool_hooks=[hook])
        return agent, tools

    @staticmethod
    def _interrupt(agent, session):
        result = run(agent.run("写文件", session=session))
        assert result.stop_reason == "interrupted", result.stop_reason
        return result

    def test_approve_executes_and_finishes(self):
        agent, tools = self._build([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="写好了"),
        ])
        session = Session()
        self._interrupt(agent, session)

        result = run(agent.resume(session, [InterruptAnswer(
            tool_call_id="c1", approved=True,
        )]))

        self.assertEqual(result.stop_reason, "final")
        self.assertEqual(result.answer, "写好了")
        self.assertEqual(result.steps, 2)  # 第 1 步中断，第 2 步收尾
        self.assertEqual(tools["write_file"].calls, 1)
        self.assertFalse(session.get_state(INTERRUPTION_KEY))
        self.assertEqual(pending_grants(session), 0)  # 通行证取用即作废
        self.assertEqual(
            [message.role for message in result.messages],
            ["system", "user", "assistant", "tool", "assistant"],
        )

    def test_deny_produces_tool_message_with_feedback(self):
        agent, tools = self._build([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="好的，不写"),
        ])
        session = Session()
        self._interrupt(agent, session)

        result = run(agent.resume(session, [InterruptAnswer(
            tool_call_id="c1", approved=False, feedback="不要写",
        )]))

        self.assertEqual(tools["write_file"].calls, 0)
        tool_messages = [m for m in result.messages if m.role == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertEqual(tool_messages[0].content, "不要写")
        self.assertEqual(tool_messages[0].tool_call_id, "c1")
        self.assertEqual(result.stop_reason, "final")

    def test_partial_approval_keeps_order(self):
        agent, tools = self._build([
            AssistantMessage(tool_calls=[
                LLMToolCall(id="c1", name="write_file", arguments={"file_path": "a.txt"}),
                LLMToolCall(id="c2", name="edit_file", arguments={"file_path": "b.txt"}),
            ]),
            AssistantMessage(content="一个执行，一个没执行"),
        ])
        session = Session()
        self._interrupt(agent, session)

        result = run(agent.resume(session, {"c1": True, "c2": False}))

        self.assertEqual(tools["write_file"].calls, 1)
        self.assertEqual(tools["edit_file"].calls, 0)
        tool_messages = [m for m in result.messages if m.role == "tool"]
        self.assertEqual([m.tool_call_id for m in tool_messages], ["c1", "c2"])
        self.assertIn("拒绝", tool_messages[1].content)
        self.assertEqual(result.stop_reason, "final")

    def test_missing_answer_is_denied(self):
        agent, tools = self._build([
            AssistantMessage(tool_calls=[
                LLMToolCall(id="c1", name="write_file", arguments={"file_path": "a.txt"}),
                LLMToolCall(id="c2", name="edit_file", arguments={"file_path": "b.txt"}),
            ]),
            AssistantMessage(content="done"),
        ])
        session = Session()
        self._interrupt(agent, session)

        result = run(agent.resume(session, {"c1": True}))  # c2 没给答案

        self.assertEqual(tools["edit_file"].calls, 0)
        self.assertEqual(
            len([m for m in result.messages if m.role == "tool"]), 2,
        )

    def test_unknown_call_id_raises_and_keeps_state(self):
        agent, _ = self._build([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="done"),
        ])
        session = Session()
        self._interrupt(agent, session)

        with self.assertRaises(ValueError):
            run(agent.resume(session, {"nope": True}))

        # 校验失败不能把现场弄丢，否则就再也恢复不了了。
        self.assertTrue(session.get_state(INTERRUPTION_KEY))

    def test_resume_without_interrupt_raises(self):
        agent, _ = self._build([AssistantMessage(content="hi")])
        with self.assertRaises(RuntimeError):
            run(agent.resume(Session(), []))

    def test_resume_after_checkpoint_reload(self):
        agent, tools = self._build([
            AssistantMessage(tool_calls=[LLMToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="写好了"),
        ])
        checkpointer = InMemoryCheckpointer()
        session = Session(session_id="s1")
        session.attach_checkpointer(checkpointer)
        self._interrupt(agent, session)

        loaded = checkpointer.load("s1")  # 模拟"另一次启动拿到快照"
        result = run(agent.resume(loaded, {"c1": True}))

        self.assertEqual(result.stop_reason, "final")
        self.assertEqual(tools["write_file"].calls, 1)


if __name__ == "__main__":
    unittest.main()
