# -*- coding: UTF-8 -*-
"""上下文溢出识别、压缩窗口和 Agent 重试测试。"""

import unittest
from typing import Any, Dict, List

from mokoko.core.context_engine import ContextEngine, ContextEngineConfig
from mokoko.core.foundation.llm import (
    AssistantMessage,
    BaseMessage,
    ModelError,
    ModelResponse,
)
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.single_agent import ReActAgent


class OverflowOnceModel:
    """第一次抛 context overflow，第二次成功。"""

    def __init__(self, message: str = "maximum context length exceeded"):
        self.message = message
        self.calls = 0
        self.received = []

    async def complete(self, messages, tools=None, **kwargs):
        self.calls += 1
        self.received.append(list(messages))
        if self.calls == 1:
            raise ModelError(self.message)
        return AssistantMessage(content="ok")


class AlwaysErrorModel:
    def __init__(self, message: str):
        self.message = message
        self.calls = 0

    async def complete(self, messages, tools=None, **kwargs):
        self.calls += 1
        raise ModelError(self.message)


class TestContextOverflow(unittest.TestCase):
    def test_is_context_overflow_error(self):
        engine = ContextEngine()
        self.assertTrue(engine.is_context_overflow_error(ModelError("maximum context length exceeded")))
        self.assertTrue(engine.is_context_overflow_error(ModelError("prompt is too long")))
        self.assertFalse(engine.is_context_overflow_error(ModelError("invalid api key")))
        self.assertFalse(engine.is_context_overflow_error(None))
        self.assertFalse(engine.is_context_overflow_error(ValueError("bad input")))

    def test_is_context_overflow_error_checks_cause(self):
        engine = ContextEngine()
        try:
            try:
                raise ModelError("prompt is too long")
            except ModelError as inner:
                raise ValueError("wrapped") from inner
        except ValueError as outer:
            self.assertTrue(engine.is_context_overflow_error(outer))

    def test_compressed_window_is_smaller(self):
        engine = ContextEngine(ContextEngineConfig(
            default_window_round_num=10,
            tool_result_max_chars=4000,
        ))
        from mokoko.core.foundation.llm import ToolMessage, UserMessage
        messages = []
        for index in range(6):
            messages.append(UserMessage(content=f"q{index}"))
            messages.append(ToolMessage(content="x" * 1000, tool_call_id=f"c{index}"))

        window = engine.build_window(messages)
        compressed = engine.build_compressed_window(messages)

        self.assertLess(
            len(compressed.context_messages),
            len(window.context_messages),
        )
        tool_text = [m.content_text() for m in compressed.context_messages if m.role == "tool"]
        self.assertTrue(all(len(text) <= 600 for text in tool_text))

    def test_agent_retries_after_overflow(self):
        model = OverflowOnceModel()
        agent = ReActAgent(model, ToolRegistry())
        import asyncio
        result = asyncio.run(agent.run("hello"))

        self.assertEqual(result.answer, "ok")
        self.assertEqual(model.calls, 2)
        self.assertEqual(result.stop_reason, "final")

    def test_agent_does_not_retry_other_model_errors(self):
        model = AlwaysErrorModel("invalid api key")
        agent = ReActAgent(model, ToolRegistry())
        import asyncio
        result = asyncio.run(agent.run("hello"))

        self.assertEqual(result.stop_reason, "model_error")
        self.assertEqual(model.calls, 1)


if __name__ == "__main__":
    unittest.main()
