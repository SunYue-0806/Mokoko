# -*- coding: UTF-8 -*-
"""ContextEngine 窗口裁剪测试。"""

import asyncio
import unittest

from mokoko.core.context_engine import (
    CharTokenCounter,
    ContextEngine,
    ContextEngineConfig,
)
from mokoko.core.foundation.llm import (
    AssistantMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)


def build_messages():
    return [
        SystemMessage(content="system"),
        UserMessage(content="q1"),
        AssistantMessage(content="a1"),
        UserMessage(content="q2"),
        AssistantMessage(tool_calls=[
            ToolCall(id="call_1", name="x", arguments="{}"),
        ]),
        ToolMessage(content="tool-1", tool_call_id="call_1"),
        AssistantMessage(content="a2"),
        UserMessage(content="q3"),
        AssistantMessage(content="a3"),
    ]


def user_texts(window):
    return [
        message.content_text()
        for message in window.context_messages
        if isinstance(message, UserMessage)
    ]


class TestContextEngine(unittest.TestCase):
    def test_round_window_keeps_recent_rounds(self):
        engine = ContextEngine(ContextEngineConfig(default_window_round_num=2))
        window = engine.build_window(build_messages(), tools=[])

        self.assertEqual([m.content_text() for m in window.system_messages], ["system"])
        self.assertEqual(user_texts(window), ["q2", "q3"])
        self.assertEqual(window.statistic.dropped_messages, 2)
        # tool_call / tool_result 仍然在同一个窗口里
        self.assertIn("tool-1", [m.content_text() for m in window.context_messages])

    def test_message_window_does_not_split_rounds(self):
        engine = ContextEngine(ContextEngineConfig(
            default_window_round_num=None,
            default_window_message_num=3,
        ))
        window = engine.build_window(build_messages())

        self.assertEqual(user_texts(window), ["q3"])
        self.assertEqual([m.content_text() for m in window.context_messages], ["q3", "a3"])

    def test_system_messages_are_preserved(self):
        engine = ContextEngine(ContextEngineConfig(default_window_round_num=1))
        window = engine.build_window(build_messages())
        self.assertEqual([m.content_text() for m in window.system_messages], ["system"])

    def test_tool_result_truncation_does_not_mutate_source(self):
        messages = [
            UserMessage(content="q"),
            ToolMessage(content="x" * 100, tool_call_id="call_1"),
        ]
        original = messages[1].content_text()
        engine = ContextEngine(ContextEngineConfig(tool_result_max_chars=10))
        window = engine.build_window(messages)

        tool_message = [
            m for m in window.context_messages if isinstance(m, ToolMessage)
        ][0]
        self.assertIn("工具结果已截断", tool_message.content_text())
        self.assertEqual(messages[1].content_text(), original)
        self.assertEqual(window.statistic.truncated_tool_results, 1)

    def test_token_limit_drops_oldest_rounds(self):
        engine = ContextEngine(ContextEngineConfig(
            default_window_round_num=None,
            max_tokens=20,
        ))
        window = engine.build_window(build_messages())

        self.assertGreater(window.statistic.dropped_messages, 0)
        self.assertIn("q3", user_texts(window))

    def test_empty_history(self):
        engine = ContextEngine()
        window = engine.build_window([])
        self.assertEqual(window.get_messages(), [])
        self.assertEqual(window.statistic.message_count, 0)

    def test_async_alias_and_token_estimate(self):
        engine = ContextEngine()
        window = asyncio.run(engine.get_context_window(build_messages()))
        self.assertGreater(window.statistic.estimated_tokens, 0)
        self.assertGreater(engine.estimate_tokens(build_messages()), 0)

    def test_char_token_counter(self):
        counter = CharTokenCounter(chars_per_token=4)
        self.assertEqual(counter.count_text(""), 0)
        self.assertEqual(counter.count_text("abcd"), 1)
        self.assertEqual(counter.count_text("abcde"), 2)
        self.assertEqual(counter.count_text("中文"), 2)
        self.assertEqual(counter.count_text("abcd中文"), 3)

    def test_stats_categories(self):
        engine = ContextEngine()
        tools = [{"type": "function", "function": {"name": "x", "parameters": {}}}]
        window = engine.build_window(build_messages(), tools=tools)
        stats = window.statistic

        self.assertGreater(stats.system_tokens, 0)
        self.assertGreater(stats.history_tokens, 0)
        self.assertGreater(stats.tool_tokens, 0)
        self.assertGreater(stats.tool_result_tokens, 0)
        self.assertEqual(
            stats.estimated_tokens,
            stats.system_tokens + stats.history_tokens + stats.tool_tokens,
        )


if __name__ == "__main__":
    unittest.main()
