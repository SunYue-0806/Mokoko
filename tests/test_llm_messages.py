# -*- coding: UTF-8 -*-
"""消息规范化测试。"""

import json
import unittest

from mokoko.core.foundation.llm import (
    AssistantMessage,
    BaseMessage,
    LLMToolCall,
    Message,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UsageMetadata,
    UserMessage,
)


class TestMessages(unittest.TestCase):
    def test_openai_nested_tool_calls_are_flattened(self):
        message = AssistantMessage(
            content=None,
            tool_calls=[{
                "id": "call_1",
                "type": "function",
                "function": {"name": "add", "arguments": '{"a": 1}'},
            }],
            finish_reason="tool_calls",
        )
        self.assertEqual(message.content, "")
        self.assertIsInstance(message.tool_calls[0], ToolCall)
        self.assertEqual(message.tool_calls[0].name, "add")
        self.assertEqual(message.tool_calls[0].arguments, '{"a": 1}')

    def test_tool_call_arguments_normalized(self):
        call = ToolCall(id="1", name="add", arguments={"a": 1, "b": 2})
        self.assertEqual(call.arguments, '{"a": 1, "b": 2}')
        self.assertEqual(call.type, "function")

    def test_llm_tool_call_positional_compatibility(self):
        call = LLMToolCall("call_1", "add", '{"a": 1}')
        self.assertEqual(call.id, "call_1")
        self.assertEqual(call.name, "add")
        self.assertEqual(call.arguments, '{"a": 1}')

    def test_content_text(self):
        self.assertEqual(UserMessage(content="hi").content_text(), "hi")
        self.assertEqual(
            AssistantMessage(content=[{"text": "a"}, "b"]).content_text(),
            "a\nb",
        )
        self.assertEqual(AssistantMessage(content=None).content_text(), "")

    def test_to_openai_dict_excludes_internal_fields(self):
        message = AssistantMessage(
            content="",
            tool_calls=[ToolCall(id="1", name="add", arguments="{}")],
            finish_reason="tool_calls",
            reasoning_content="thinking",
            metadata={"trace": "x"},
            usage_metadata=UsageMetadata(total_tokens=3),
        )
        data = message.to_openai_dict()
        self.assertEqual(data["role"], "assistant")
        self.assertEqual(data["tool_calls"][0]["function"]["name"], "add")
        self.assertNotIn("finish_reason", data)
        self.assertNotIn("metadata", data)
        self.assertNotIn("usage_metadata", data)
        self.assertNotIn("reasoning_content", data)

    def test_to_dict_and_model_dump(self):
        message = AssistantMessage(
            content="hi",
            finish_reason="stop",
            usage_metadata=UsageMetadata(total_tokens=3),
        )
        data = message.to_dict()
        self.assertEqual(data["finish_reason"], "stop")
        self.assertEqual(data["usage_metadata"]["total_tokens"], 3)
        self.assertEqual(message.model_dump(), data)
        json.dumps(data, ensure_ascii=False)

    def test_message_factory(self):
        self.assertIsInstance(Message("system", "s"), SystemMessage)
        self.assertIsInstance(Message("user", "u"), UserMessage)
        self.assertIsInstance(Message("assistant", content="a"), AssistantMessage)
        self.assertIsInstance(Message("tool", "t", tool_call_id="1"), ToolMessage)
        self.assertIsInstance(Message("custom", "c"), BaseMessage)

    def test_tool_message(self):
        message = ToolMessage(content="ok", tool_call_id="call_1", metadata={"k": "v"})
        self.assertEqual(message.to_openai_dict(), {
            "role": "tool",
            "content": "ok",
            "tool_call_id": "call_1",
        })
        self.assertEqual(message.to_dict()["metadata"], {"k": "v"})

    def test_tool_message_requires_tool_call_id(self):
        with self.assertRaises(Exception):
            ToolMessage(content="ok")


if __name__ == "__main__":
    unittest.main()
