# -*- coding: UTF-8 -*-
"""恢复时使用的人工答案。

L1.2 只定义结构、存进 ``InterruptionState.answers``；真正消费它的是
L1.3 的 ``ReActAgent.resume()``。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class InterruptAnswer:
    """针对某一个 ``tool_call_id`` 的决定。"""

    tool_call_id: str
    approved: bool
    feedback: str = ""
    remember: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool_call_id": self.tool_call_id,
            "approved": bool(self.approved),
            "feedback": self.feedback,
            "remember": bool(self.remember),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "InterruptAnswer":
        return cls(
            tool_call_id=str(data.get("tool_call_id") or ""),
            approved=bool(data.get("approved")),
            feedback=str(data.get("feedback") or ""),
            remember=bool(data.get("remember")),
        )


__all__ = ["InterruptAnswer"]
