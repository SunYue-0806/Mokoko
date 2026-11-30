# -*- coding: UTF-8 -*-
"""工具注册表：按名字登记、查找工具。

这一层只负责"管理"，不负责执行：执行仍然由工具自身的
``invoke`` / ``stream`` 完成。把它和 Tool 分开，是为了让工具的定义
与工具的收纳互不干扰。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from mokoko.core.common.exception.codes import StatusCode
from mokoko.core.common.exception.errors import build_error
from mokoko.core.foundation.tool.tool import Tool
from mokoko.core.foundation.tool.models import ToolExposure, ToolInfo


class ToolRegistry:
    """进程内的工具登记表，用工具名作为唯一键。"""

    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        """登记一个工具，并返回它本身，方便链式书写。"""
        name = tool.card.name
        if not name:
            raise build_error(
                StatusCode.TOOL_CARD_INVALID,
                card=tool.card,
                reason="工具名不能为空",
            )
        if name in self._tools:
            raise build_error(
                StatusCode.TOOL_CARD_INVALID,
                card=tool.card,
                reason=f"工具 '{name}' 已存在，不能重复登记",
            )
        self._tools[name] = tool
        return tool

    def register_all(self, *tools: Tool) -> None:
        """批量登记。"""
        for item in tools:
            self.register(item)

    def unregister(self, name: str) -> Optional[Tool]:
        """移除工具；不存在时返回 None。"""
        return self._tools.pop(name, None)

    def get(self, name: str) -> Optional[Tool]:
        """按名字取工具；不存在时返回 None。"""
        return self._tools.get(name)

    def list(self) -> List[Tool]:
        """返回全部工具（按登记顺序）。"""
        return list(self._tools.values())

    def tool_infos(self) -> List[ToolInfo]:
        """生成可以直接交给模型的工具描述列表。"""
        return [item.card.tool_info() for item in self._tools.values()]

    def convert_to_tool_info(
            self,
            *,
            exposure: Optional[ToolExposure] = None,
    ) -> List[Dict[str, Any]]:
        """生成 OpenAI function calling 格式的工具列表。

        Args:
            exposure: 只返回指定曝光策略的工具；None 表示全部。
        """
        tools = list(self._tools.values())
        if exposure is not None:
            tools = [tool for tool in tools if tool.card.exposure == exposure]
        return [tool.card.to_openai_spec() for tool in tools]

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)


__all__ = ["ToolRegistry"]
