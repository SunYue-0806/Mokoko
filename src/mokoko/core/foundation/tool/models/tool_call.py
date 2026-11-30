# -*- coding: UTF-8 -*-
"""一次工具调用请求。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping

from mokoko.core.foundation.tool.utils.args import parse_arguments


@dataclass
class ToolCall:
    """一次工具调用请求，格式与模型返回的 tool_call 对齐。"""

    id: str
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_value(cls, value: "ToolCall | Mapping[str, Any]") -> "ToolCall":
        if isinstance(value, cls):
            if isinstance(value.arguments, dict):
                return value
            return cls(id=value.id, name=value.name, arguments=parse_arguments(value.arguments))
        if isinstance(value, Mapping):
            return cls(
                id=str(value.get("id") or ""),
                name=str(value.get("name") or ""),
                arguments=parse_arguments(value.get("arguments")),
            )
        raise TypeError(f"不支持的 tool_call 类型：{type(value)!r}")

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}


__all__ = ["ToolCall"]
