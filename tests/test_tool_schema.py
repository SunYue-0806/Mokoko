# -*- coding: UTF-8 -*-
"""工具 schema / 卡片 / 结果渲染测试。"""

import unittest

from pydantic import BaseModel

from mokoko.core.foundation.tool import (
    ToolCard,
    ToolInfo,
    ToolOutput,
    render_tool_output,
)


class Params(BaseModel):
    x: int


class TestToolSchema(unittest.TestCase):
    def test_tool_info_spec_with_dict(self):
        info = ToolInfo(
            name="add",
            description="相加",
            parameters={"type": "object", "properties": {"a": {"type": "integer"}}},
        )
        spec = info.to_openai_spec()
        self.assertEqual(spec["type"], "function")
        self.assertEqual(spec["function"]["name"], "add")
        self.assertEqual(spec["function"]["description"], "相加")
        self.assertEqual(spec["function"]["parameters"]["type"], "object")

    def test_tool_info_spec_with_pydantic_model(self):
        info = ToolInfo(name="run", parameters=Params)
        spec = info.to_openai_spec()
        self.assertEqual(spec["function"]["parameters"]["type"], "object")
        self.assertIn("x", spec["function"]["parameters"]["properties"])

    def test_tool_info_spec_empty_parameters(self):
        spec = ToolInfo(name="noop").to_openai_spec()
        self.assertEqual(spec["function"]["parameters"], {"type": "object", "properties": {}})

    def test_tool_card_spec(self):
        card = ToolCard(
            name="echo",
            description="回显",
            input_params={"type": "object", "properties": {"text": {"type": "string"}}},
        )
        spec = card.to_openai_spec()
        self.assertEqual(spec["function"]["name"], "echo")
        self.assertEqual(spec["function"]["parameters"]["properties"]["text"]["type"], "string")

    def test_render_tool_output(self):
        self.assertEqual(
            render_tool_output(ToolOutput(success=True, data={"content": "ok"})),
            "ok",
        )
        self.assertEqual(
            render_tool_output(ToolOutput(success=False, error="bad")),
            "bad",
        )


if __name__ == "__main__":
    unittest.main()
