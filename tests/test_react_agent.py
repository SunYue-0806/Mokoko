# -*- coding: UTF-8 -*-
"""ReActAgent 循环测试。"""

import tempfile
import unittest
from pathlib import Path

from mokoko.core.foundation.llm import (
    AssistantMessage,
    BaseMessage,
    ScriptedModel,
    ToolCall,
    ToolMessage,
)
from mokoko.core.context_engine import ContextEngine, ContextEngineConfig
from mokoko.core.foundation.tool import ToolRegistry, tool
from mokoko.core.session import Session
from mokoko.core.single_agent import ReActAgent
from mokoko.harness.tools import create_file_tools


@tool
def add(a: int, b: int) -> int:
    """两数相加。"""
    return a + b


@tool
def multiply(a: int, b: int) -> int:
    """两数相乘。"""
    return a * b


class TestReActAgent(unittest.IsolatedAsyncioTestCase):
    async def test_single_tool_loop(self):
        registry = ToolRegistry()
        registry.register(add)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="add", arguments='{"a": 2, "b": 3}'),
            ]),
            AssistantMessage(content="2 + 3 = 5"),
        ])

        result = await ReActAgent(model, registry).run("算一下")

        self.assertEqual(result.answer, "2 + 3 = 5")
        self.assertEqual(result.steps, 2)
        self.assertEqual(result.stop_reason, "final")
        self.assertEqual(len(result.tool_results), 1)
        self.assertEqual(result.tool_results[0].content, "5")
        self.assertIsInstance(result.messages[0], BaseMessage)
        self.assertIsInstance(result.messages[3], ToolMessage)
        self.assertEqual(result.messages[3].tool_call_id, "call_1")

    async def test_no_tool_call(self):
        model = ScriptedModel([AssistantMessage(content="你好")])
        result = await ReActAgent(model, ToolRegistry()).run("hi")

        self.assertEqual(result.answer, "你好")
        self.assertEqual(result.steps, 1)
        self.assertEqual(result.messages[-1].role, "assistant")

    async def test_multiple_tools_and_id_fallback(self):
        registry = ToolRegistry()
        registry.register_all(add, multiply)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(name="add", arguments={"a": 1, "b": 2}),
                ToolCall(id="call_2", name="multiply", arguments={"a": 3, "b": 4}),
            ]),
            AssistantMessage(content="done"),
        ])

        result = await ReActAgent(model, registry).run("multi")

        self.assertEqual([r.content for r in result.tool_results], ["3", "12"])
        self.assertEqual(result.messages[2].tool_calls[0].id, "call_1_0")
        self.assertEqual(result.messages[3].tool_call_id, "call_1_0")
        self.assertEqual(result.messages[4].tool_call_id, "call_2")

    async def test_max_steps(self):
        registry = ToolRegistry()
        registry.register(add)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id=f"call_{i}", name="add", arguments='{"a": 1, "b": 1}'),
            ])
            for i in range(5)
        ])

        result = await ReActAgent(model, registry, max_steps=2).run("loop")

        self.assertEqual(result.steps, 2)
        self.assertEqual(result.stop_reason, "max_steps")
        self.assertIn("最大步数", result.answer)

    async def test_model_error(self):
        result = await ReActAgent(ScriptedModel([]), ToolRegistry()).run("err")

        self.assertEqual(result.stop_reason, "model_error")
        self.assertIn("没有更多预设响应", result.error)

    async def test_unknown_tool_recovery(self):
        model = ScriptedModel([
            AssistantMessage(tool_calls=[ToolCall(id="1", name="nope", arguments="{}")]),
            AssistantMessage(content="工具不可用，我直接回答"),
        ])
        result = await ReActAgent(model, ToolRegistry()).run("test")

        self.assertFalse(result.tool_results[0].success)
        self.assertIn("工具不存在", result.tool_results[0].content)
        self.assertEqual(result.answer, "工具不可用，我直接回答")

    async def test_session_multi_turn(self):
        session = Session()
        model = ScriptedModel([
            AssistantMessage(content="第一轮回答"),
            AssistantMessage(content="第二轮回答"),
        ])
        agent = ReActAgent(model, ToolRegistry())

        first = await agent.run("第一轮", session=session)
        second = await agent.run("第二轮", session=session)

        self.assertIs(first.session, session)
        self.assertEqual(second.session_id, session.get_session_id())
        self.assertEqual(second.answer, "第二轮回答")

        second_call = model.calls[1]["messages"]
        self.assertEqual([m["role"] for m in second_call], ["system", "user", "assistant", "user"])
        self.assertEqual([m.role for m in session.get_messages()],
                         ["system", "user", "assistant", "user", "assistant"])
        self.assertEqual(sum(1 for m in session.get_messages() if m.role == "system"), 1)

    async def test_context_window_truncates_tool_result(self):
        @tool
        def long_text() -> str:
            """返回长文本。"""
            return "x" * 200

        registry = ToolRegistry()
        registry.register(long_text)

        def second_turn(messages, tools):
            tool_message = [m for m in messages if m.role == "tool"][-1]
            text = tool_message.content_text()
            self.assertIn("工具结果已截断", text)
            self.assertLess(len(text), 200)
            return AssistantMessage(content="done")

        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="long_text", arguments="{}"),
            ]),
            second_turn,
        ])
        agent = ReActAgent(
            model,
            registry,
            context_engine=ContextEngine(ContextEngineConfig(tool_result_max_chars=20)),
        )
        result = await agent.run("长文本")

        self.assertEqual(result.answer, "done")
        full_tool = [m for m in result.session.get_messages() if m.role == "tool"][-1]
        self.assertEqual(len(full_tool.content_text()), 200)

    async def test_context_round_trim_in_model_call(self):
        session = Session()
        seen = []

        def second_turn(messages, tools):
            seen.extend(
                m.content_text() for m in messages if m.role == "user"
            )
            return AssistantMessage(content="b")

        model = ScriptedModel([
            AssistantMessage(content="a"),
            second_turn,
        ])
        agent = ReActAgent(
            model,
            ToolRegistry(),
            context_engine=ContextEngine(ContextEngineConfig(
                default_window_round_num=1,
                tool_result_max_chars=0,
            )),
        )

        await agent.run("A", session=session)
        await agent.run("B", session=session)

        self.assertEqual(seen, ["B"])
        self.assertEqual([m.content_text() for m in session.get_messages()
                          if m.role == "user"], ["A", "B"])

    async def test_file_tool_integration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "a.txt").write_text("hello mokoko\n", encoding="utf-8")
            registry = ToolRegistry()
            registry.register_all(*create_file_tools(path))

            def second_turn(messages, tools):
                self.assertEqual(messages[-1].role, "tool")
                return AssistantMessage(content=f"文件内容：{messages[-1].content_text()}")

            model = ScriptedModel([
                AssistantMessage(tool_calls=[
                    ToolCall(id="call_1", name="read_file", arguments='{"file_path": "a.txt"}'),
                ]),
                second_turn,
            ])

            result = await ReActAgent(model, registry).run("读一下 a.txt")

        self.assertIn("hello mokoko", result.answer)
        self.assertEqual(result.tool_results[0].name, "read_file")
        self.assertTrue(result.tool_results[0].success)


if __name__ == "__main__":
    unittest.main()
