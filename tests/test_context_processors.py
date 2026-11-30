# -*- coding: UTF-8 -*-
"""上下文处理器测试。"""

import tempfile
import unittest
from pathlib import Path

from mokoko.core.context_engine import (
    ContextEngine,
    ContextEngineConfig,
    ContextProcessorContext,
    MessageOffloader,
    ToolResultBudgetProcessor,
    ToolResultWindowProcessor,
)
from mokoko.core.foundation.llm import ToolMessage, UserMessage


def tool_messages(count):
    return [
        ToolMessage(content=f"result-{index}", tool_call_id=f"call_{index}")
        for index in range(count)
    ]


class TestContextProcessors(unittest.TestCase):
    def test_tool_result_window(self):
        messages = tool_messages(4)
        processor = ToolResultWindowProcessor(keep_last=2)
        result = processor.process(
            messages,
            ContextProcessorContext(config=ContextEngineConfig()),
        )

        self.assertEqual(result[0].content_text(), "[较早的工具结果已省略]")
        self.assertEqual(result[1].content_text(), "[较早的工具结果已省略]")
        self.assertEqual(result[2].content_text(), "result-2")
        self.assertEqual(result[2].tool_call_id, "call_2")

    def test_tool_result_budget(self):
        messages = [ToolMessage(content="x" * 100, tool_call_id="1")]
        processor = ToolResultBudgetProcessor(max_chars=10)
        result = processor.process(
            messages,
            ContextProcessorContext(config=ContextEngineConfig()),
        )

        self.assertIn("工具结果已截断", result[0].content_text())
        self.assertTrue(result[0].content_text().startswith("x" * 10))

    def test_message_offloader(self):
        with tempfile.TemporaryDirectory() as directory:
            text = "head" + ("x" * 100) + "tail"
            messages = [ToolMessage(content=text, tool_call_id="1")]
            processor = MessageOffloader(
                directory,
                threshold_chars=20,
                head_chars=4,
                tail_chars=4,
            )
            result = processor.process(
                messages,
                ContextProcessorContext(config=ContextEngineConfig()),
            )

            content = result[0].content_text()
            self.assertIn("offload", content)
            files = list(Path(directory).glob("tool_result_*.txt"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].read_text(encoding="utf-8"), text)

    def test_context_engine_applies_processors(self):
        engine = ContextEngine(
            ContextEngineConfig(tool_result_max_chars=0),
            processors=[ToolResultWindowProcessor(keep_last=1)],
        )
        messages = [UserMessage(content="q"), *tool_messages(3)]
        window = engine.build_window(messages)

        contents = [m.content_text() for m in window.context_messages]
        self.assertIn("[较早的工具结果已省略]", contents)
        self.assertIn("result-2", contents)
        self.assertNotIn("result-0", contents)


if __name__ == "__main__":
    unittest.main()
