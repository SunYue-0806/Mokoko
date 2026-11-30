# -*- coding: UTF-8 -*-
"""工具 Hook 上下文。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ToolHookContext:
    """一次工具调用的 Hook 上下文。"""

    tool_call: Any
    tool: Any
    arguments: Dict[str, Any] = field(default_factory=dict)
    result: Any = None
    error: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    session: Any = None
    denied: bool = False
    deny_message: str = ""

    @property
    def tool_name(self) -> str:
        return str(getattr(self.tool_call, "name", "") or "")

    @property
    def call_id(self) -> str:
        return str(getattr(self.tool_call, "id", "") or "")

    def deny(self, message: str = "") -> None:
        """拒绝本次工具调用。"""
        self.denied = True
        self.deny_message = message or f"工具调用被拒绝：{self.tool_name}"


__all__ = ["ToolHookContext"]
