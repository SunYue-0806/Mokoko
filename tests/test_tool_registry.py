# -*- coding: UTF-8 -*-
"""ToolRegistry 测试。"""

import unittest

from mokoko.core.foundation.tool import (
    ToolCard,
    ToolExposure,
    ToolRegistry,
    tool,
)


@tool
def add(a: int, b: int) -> int:
    """两数相加。"""
    return a + b


@tool(card=ToolCard(name="hidden", description="隐藏", exposure=ToolExposure.DEFERRED))
def hidden(x: int) -> int:
    """隐藏工具。"""
    return x


class TestToolRegistry(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.registry.register_all(add, hidden)

    def test_register_get_list(self):
        self.assertIs(self.registry.get("add"), add)
        self.assertIn("add", self.registry)
        self.assertEqual(len(self.registry), 2)
        self.assertEqual([t.card.name for t in self.registry.list()], ["add", "hidden"])

    def test_duplicate_register(self):
        with self.assertRaises(Exception):
            self.registry.register(add)

    def test_unregister(self):
        self.assertIs(self.registry.unregister("add"), add)
        self.assertIsNone(self.registry.get("add"))
        self.assertIsNone(self.registry.unregister("nope"))

    def test_convert_to_tool_info(self):
        all_specs = self.registry.convert_to_tool_info()
        direct_specs = self.registry.convert_to_tool_info(exposure=ToolExposure.DIRECT)
        self.assertEqual([s["function"]["name"] for s in all_specs], ["add", "hidden"])
        self.assertEqual([s["function"]["name"] for s in direct_specs], ["add"])

    def test_tool_infos(self):
        infos = self.registry.tool_infos()
        self.assertEqual([info.name for info in infos], ["add", "hidden"])
        self.assertEqual(infos[0].parameters["type"], "object")


if __name__ == "__main__":
    unittest.main()
