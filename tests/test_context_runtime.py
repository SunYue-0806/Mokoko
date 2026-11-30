# -*- coding: UTF-8 -*-
"""ContextEngine 运行时能力测试：Context 池、压缩、用量、窗口变化。"""

import asyncio
import unittest

from mokoko.core.context_engine import (
    ContextEngine,
    ContextEngineConfig,
    ContextWindowChange,
)
from mokoko.core.foundation.llm import (
    AssistantMessage,
    ModelError,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from mokoko.core.session import Session


def rounds(count: int):
    messages = []
    for index in range(count):
        messages.append(UserMessage(content=f"q{index}"))
        messages.append(AssistantMessage(content=f"a{index}"))
    return messages


class TestContextRuntime(unittest.IsolatedAsyncioTestCase):
    def test_context_pool_save_and_restore(self):
        session = Session("s1")
        engine = ContextEngine()
        context = engine.create_context("main", session)
        context.add_messages([UserMessage(content="hello")])

        states = asyncio.run(engine.save_contexts(session))
        self.assertIn("main", states)
        self.assertEqual(len(engine.list_context_ids("s1")), 1)

        engine2 = ContextEngine()
        restored = engine2.create_context("main", session)
        self.assertEqual(restored.get_messages()[0].content_text(), "hello")

    async def test_compress_context(self):
        config = ContextEngineConfig(
            compression_strategy="truncate",
            compression_keep_recent_rounds=1,
        )
        session = Session()
        engine = ContextEngine(config)
        context = engine.create_context("main", session)
        context.set_messages(rounds(3))

        result = await engine.compress_context("main", session)
        self.assertEqual(result["result"], "compressed")
        self.assertEqual(len(context.get_messages()), 2)

    async def test_recover_from_overflow(self):
        config = ContextEngineConfig(
            compression_strategy="truncate",
            compression_keep_recent_rounds=1,
        )
        session = Session()
        engine = ContextEngine(config)
        engine.create_context("main", session).set_messages(rounds(3))

        recovered = await engine.recover_from_model_exception(
            context_id="main",
            session=session,
            exception=ModelError("maximum context length exceeded"),
        )
        self.assertTrue(recovered)

    async def test_recover_from_non_overflow(self):
        engine = ContextEngine()
        session = Session()
        engine.create_context("main", session).set_messages(rounds(3))
        recovered = await engine.recover_from_model_exception(
            context_id="main",
            session=session,
            exception=ModelError("invalid api key"),
        )
        self.assertFalse(recovered)

    def test_usage_report_and_stats(self):
        engine = ContextEngine()
        tools = [{"type": "function", "function": {"name": "x", "parameters": {}}}]
        window = engine.build_window([
            SystemMessage(content="system"),
            UserMessage(content="q"),
            ToolMessage(content="tool", tool_call_id="1"),
        ], tools=tools)

        self.assertEqual(
            window.statistic.estimated_tokens,
            window.statistic.system_tokens
            + window.statistic.history_tokens
            + window.statistic.tool_tokens,
        )
        self.assertEqual(window.usage.total_tokens, window.statistic.estimated_tokens)
        self.assertGreater(window.usage.system_tokens, 0)
        self.assertGreater(window.usage.tool_tokens, 0)

    def test_window_change_detection(self):
        engine = ContextEngine()
        context = engine.create_context("main", Session())
        context.add_messages(rounds(1))
        first = context.get_context_window()
        context.add_messages([UserMessage(content="q2"), AssistantMessage(content="a2")])
        second = context.get_context_window()

        change = context.detect_context_window_change(second)
        self.assertIsInstance(change, ContextWindowChange)
        self.assertTrue(change.changed)
        self.assertGreater(change.added_messages, 0)

    def test_window_mutator(self):
        engine = ContextEngine()
        engine.register_window_mutator(
            lambda context, window: window.model_copy(
                update={"context_messages": window.context_messages[-1:]}
            )
        )
        window = engine.build_window(rounds(3))
        self.assertEqual(len(window.context_messages), 1)

    def test_content_sanitize(self):
        engine = ContextEngine()
        window = engine.build_window([UserMessage(content="a\x00b\nc")])
        self.assertEqual(window.context_messages[0].content_text(), "ab\nc")

    def test_summary_processor(self):
        engine = ContextEngine(ContextEngineConfig(
            processors=[("dialogue_compressor", {"keep_recent_rounds": 1})],
        ))
        window = engine.build_window([
            SystemMessage(content="system"),
            *rounds(3),
        ])
        self.assertTrue(any("[之前的对话摘要]" in m.content_text()
                            for m in window.system_messages))
        self.assertEqual(len([
            m for m in window.context_messages if m.role == "user"
        ]), 1)

    def test_offload_store_reload(self):
        engine = ContextEngine()
        handle = engine.offload_store.save("long content")
        self.assertEqual(engine.reload(handle), "long content")

    def test_register_custom_processor(self):
        from mokoko.core.context_engine import ContextProcessor

        class UpperProcessor(ContextProcessor):
            name = "upper"

            def process(self, messages, context=None):
                return [
                    m.model_copy(update={"content": m.content_text().upper()})
                    for m in messages
                ]

        engine = ContextEngine(processors=[UpperProcessor()])
        window = engine.build_window([UserMessage(content="hello")])
        self.assertEqual(window.context_messages[0].content_text(), "HELLO")


if __name__ == "__main__":
    unittest.main()
