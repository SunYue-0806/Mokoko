# -*- coding: UTF-8 -*-
"""一次工具调用的执行结果。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class ToolResult:
    """一次工具调用的执行结果。"""

    call_id: str
    name: str
    success: bool
    content: str
    error: Optional[str] = None
    attempts: int = 1
    elapsed: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "call_id": self.call_id,
            "name": self.name,
            "success": self.success,
            "content": self.content,
            "error": self.error,
            "attempts": self.attempts,
            "elapsed": round(self.elapsed, 4),
        }

    def to_message(self) -> Dict[str, Any]:
        return {
            "role": "tool",
            "tool_call_id": self.call_id,
            "content": self.content,
        }


__all__ = ["ToolResult"]
