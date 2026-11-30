# -*- coding: UTF-8 -*-
"""OpenAI 兼容客户端测试（本地 HTTP 服务，不联网）。"""

import time
import unittest

from mokoko.core.foundation.llm import (
    AssistantMessage,
    ModelError,
    OpenAICompatibleModel,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from tests.support import http_server


TOOL_CALL_RESPONSE = {
    "id": "resp_1",
    "model": "test-model",
    "choices": [{
        "message": {
            "role": "assistant",
            "content": None,
            "reasoning_content": "thinking",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {"name": "add", "arguments": '{"a": 2, "b": 3}'},
            }],
        },
        "finish_reason": "tool_calls",
    }],
    "usage": {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "prompt_tokens_details": {"cached_tokens": 2},
        "completion_tokens_details": {"reasoning_tokens": 1},
    },
}


class TestOpenAICompatibleModel(unittest.IsolatedAsyncioTestCase):
    async def test_parse_tool_calls_and_usage(self):
        with http_server(lambda payload, state: TOOL_CALL_RESPONSE) as (base, state):
            model = OpenAICompatibleModel("test-model", api_key="sk-test", base_url=base)
            response = await model.complete([UserMessage(content="hi")])

        self.assertIsInstance(response, AssistantMessage)
        self.assertEqual(response.content, "")
        self.assertEqual(response.finish_reason, "tool_calls")
        self.assertEqual(response.reasoning_content, "thinking")
        self.assertEqual(response.response_id, "resp_1")
        self.assertEqual(response.response_model, "test-model")
        self.assertIsInstance(response.tool_calls[0], ToolCall)
        self.assertEqual(response.tool_calls[0].name, "add")
        self.assertEqual(response.usage_metadata.input_tokens, 10)
        self.assertEqual(response.usage_metadata.output_tokens, 5)
        self.assertEqual(response.usage_metadata.total_tokens, 15)
        self.assertEqual(response.usage_metadata.cache_tokens, 2)
        self.assertEqual(response.usage_metadata.reasoning_tokens, 1)
        self.assertEqual(state["requests"][0]["headers"]["Authorization"], "Bearer sk-test")

    async def test_request_serialization(self):
        responder = lambda payload, state: {
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}]
        }
        with http_server(responder) as (base, state):
            model = OpenAICompatibleModel("test-model", api_key="k", base_url=base)
            await model.complete([
                SystemMessage(content="sys", metadata={"internal": True}),
                UserMessage(content="hi"),
                AssistantMessage(
                    content="",
                    tool_calls=[ToolCall(id="call_1", name="add", arguments="{}")],
                    finish_reason="tool_calls",
                    reasoning_content="thinking",
                    metadata={"internal": True},
                ),
                ToolMessage(content="5", tool_call_id="call_1"),
            ])

        messages = state["requests"][0]["payload"]["messages"]
        self.assertEqual(messages[0], {"role": "system", "content": "sys"})
        assistant = messages[2]
        self.assertEqual(assistant["tool_calls"][0]["function"]["name"], "add")
        self.assertNotIn("metadata", assistant)
        self.assertNotIn("finish_reason", assistant)
        self.assertNotIn("reasoning_content", assistant)
        self.assertEqual(messages[3]["tool_call_id"], "call_1")

    async def test_http_error(self):
        with http_server(lambda payload, state: (500, "boom", "text/plain")) as (base, state):
            model = OpenAICompatibleModel("test", api_key="k", base_url=base)
            with self.assertRaises(ModelError) as ctx:
                await model.complete([UserMessage(content="hi")])

        self.assertEqual(ctx.exception.status, 500)
        self.assertIn("HTTP 500", str(ctx.exception))

    async def test_bad_json(self):
        with http_server(lambda payload, state: (200, b"not json", "application/json")) as (base, state):
            model = OpenAICompatibleModel("test", api_key="k", base_url=base)
            with self.assertRaises(ModelError) as ctx:
                await model.complete([UserMessage(content="hi")])

        self.assertIn("JSON", str(ctx.exception))

    async def test_missing_choices(self):
        with http_server(lambda payload, state: {"choices": []}) as (base, state):
            model = OpenAICompatibleModel("test", api_key="k", base_url=base)
            with self.assertRaises(ModelError) as ctx:
                await model.complete([UserMessage(content="hi")])

        self.assertIn("choices", str(ctx.exception))

    async def test_timeout(self):
        def responder(payload, state):
            time.sleep(0.3)
            return {"choices": [{"message": {"role": "assistant", "content": "late"}}]}

        with http_server(responder) as (base, state):
            model = OpenAICompatibleModel("test", api_key="k", base_url=base, timeout=0.1)
            started = time.monotonic()
            with self.assertRaises(ModelError) as ctx:
                await model.complete([UserMessage(content="hi")])

        self.assertIn("超时", str(ctx.exception))
        self.assertLess(time.monotonic() - started, 0.9)


if __name__ == "__main__":
    unittest.main()
