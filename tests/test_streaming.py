# -*- coding: UTF-8 -*-
"""流式输出测试：chunk 累加、OpenAI SSE、Agent stream。"""

import json
import unittest

from mokoko.core.foundation.llm import (
    AssistantMessage,
    AssistantMessageChunk,
    ModelError,
    OpenAICompatibleModel,
    ScriptedModel,
    StreamAccumulator,
    ToolCall,
    ToolCallDelta,
)
from mokoko.core.foundation.tool import ToolRegistry, tool
from mokoko.harness.security.permission import PermissionHook
from mokoko.core.session import Session
from mokoko.core.single_agent import AgentStreamEventType, ReActAgent
from tests.support import FakeTool, http_server


def sse(*payloads):
    lines = [f"data: {json.dumps(item, ensure_ascii=False)}\n\n" for item in payloads]
    return "".join(lines) + "data: [DONE]\n\n"


class TestStreamAccumulator(unittest.TestCase):
    def test_content_and_reasoning(self):
        acc = StreamAccumulator()
        acc.add(AssistantMessageChunk(content="你"))
        acc.add(AssistantMessageChunk(content="好", reasoning_content="想"))
        message = acc.message()
        self.assertEqual(message.content_text(), "你好")
        self.assertEqual(message.reasoning_content, "想")

    def test_tool_call_fragments(self):
        acc = StreamAccumulator()
        acc.add(AssistantMessageChunk(tool_call_deltas=[
            ToolCallDelta(index=0, id="call_1", name="add", arguments='{"a":'),
        ]))
        acc.add(AssistantMessageChunk(tool_call_deltas=[
            ToolCallDelta(index=0, arguments='1}'),
        ]))
        message = acc.message()
        self.assertEqual(message.tool_calls[0].id, "call_1")
        self.assertEqual(message.tool_calls[0].name, "add")
        self.assertEqual(message.tool_calls[0].arguments, '{"a":1}')


class TestOpenAIStreaming(unittest.IsolatedAsyncioTestCase):
    async def test_sse_content(self):
        body = sse(
            {"id": "r1", "model": "m", "choices": [
                {"delta": {"content": "你"}, "finish_reason": None},
            ]},
            {"id": "r1", "model": "m", "choices": [
                {"delta": {"content": "好"}, "finish_reason": "stop"},
            ]},
            {"choices": [], "usage": {
                "prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5,
            }},
        )
        with http_server(lambda payload, state: (200, body, "text/event-stream")) as (url, state):
            model = OpenAICompatibleModel(model="m", base_url=url)
            chunks = [chunk async for chunk in model.stream([])]

        self.assertEqual([c.content for c in chunks if c.content], ["你", "好"])
        self.assertEqual(state["requests"][0]["payload"]["stream"], True)

        acc = StreamAccumulator()
        for chunk in chunks:
            acc.add(chunk)
        self.assertEqual(acc.message().content_text(), "你好")
        self.assertEqual(acc.message().usage_metadata.total_tokens, 5)

    async def test_sse_tool_call_fragments(self):
        body = sse(
            {"id": "r1", "model": "m", "choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "call_1",
                "function": {"name": "add", "arguments": '{"a":'},
            }]}, "finish_reason": None}]},
            {"id": "r1", "model": "m", "choices": [{"delta": {"tool_calls": [{
                "index": 0, "function": {"arguments": "1}"},
            }]}, "finish_reason": "tool_calls"}]},
        )
        with http_server(lambda payload, state: (200, body, "text/event-stream")) as (url, state):
            model = OpenAICompatibleModel(model="m", base_url=url)
            acc = StreamAccumulator()
            async for chunk in model.stream([]):
                acc.add(chunk)

        call = acc.message().tool_calls[0]
        self.assertEqual(call.name, "add")
        self.assertEqual(call.arguments, '{"a":1}')


class TestAgentStreaming(unittest.IsolatedAsyncioTestCase):
    async def test_stream_no_tools(self):
        model = ScriptedModel([AssistantMessage(content="你好世界，这是流式输出")])
        agent = ReActAgent(model, ToolRegistry())
        session = Session()

        events = [event async for event in agent.stream("hi", session=session)]

        deltas = [e for e in events if e.type == AgentStreamEventType.LLM_DELTA]
        self.assertGreater(len(deltas), 1)
        self.assertEqual(events[-1].type, AgentStreamEventType.FINAL)
        self.assertEqual(events[-1].payload["answer"], "你好世界，这是流式输出")

        self.assertEqual(events[-1].payload["session_id"], session.get_session_id())
        self.assertEqual(
            [m.role for m in session.get_messages()],
            ["system", "user", "assistant"],
        )

    async def test_stream_with_tool(self):
        @tool
        def add(a: int, b: int) -> int:
            """两数相加。"""
            return a + b

        registry = ToolRegistry()
        registry.register(add)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="add", arguments='{"a":1,"b":2}'),
            ]),
            AssistantMessage(content="结果是 3"),
        ])
        agent = ReActAgent(model, registry)

        events = [event async for event in agent.stream("1+2")]
        types = [event.type for event in events]

        self.assertIn(AgentStreamEventType.TOOL_START, types)
        self.assertIn(AgentStreamEventType.TOOL_RESULT, types)
        self.assertEqual(events[-1].payload["answer"], "结果是 3")
        self.assertEqual(events[-1].payload["tool_results"][0]["content"], "3")

    async def test_stream_overflow_retries_once(self):
        class OverflowOnceStreamModel:
            def __init__(self):
                self.calls = 0

            async def stream(self, messages, tools=None, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise ModelError("maximum context length exceeded")
                yield AssistantMessageChunk(content="ok")

        model = OverflowOnceStreamModel()
        agent = ReActAgent(model, ToolRegistry())

        events = [event async for event in agent.stream("hi")]

        self.assertEqual(model.calls, 2)
        self.assertEqual(events[-1].type, AgentStreamEventType.FINAL)
        self.assertEqual(events[-1].payload["answer"], "ok")

    async def test_stream_permission_denial(self):
        tool = FakeTool("danger")
        registry = ToolRegistry()
        registry.register(tool)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="danger", arguments="{}"),
            ]),
            AssistantMessage(content="已取消危险操作"),
        ])
        agent = ReActAgent(
            model,
            registry,
            tool_hooks=[PermissionHook(deny_tools={"danger"})],
        )

        events = [event async for event in agent.stream("执行危险工具")]
        tool_result = [
            event for event in events if event.type == AgentStreamEventType.TOOL_RESULT
        ][0]

        self.assertEqual(tool.calls, 0)
        self.assertFalse(tool_result.payload["success"])
        self.assertIn("工具调用被拒绝", tool_result.payload["content"])


if __name__ == "__main__":
    unittest.main()
