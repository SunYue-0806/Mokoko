# -*- coding: UTF-8 -*-
"""一次「需要人工介入」的工具调用请求。

它只承载信息：哪个工具、什么参数、为什么停下。判定在
``PermissionEngine``，恢复在 ``ReActAgent.resume()``，这里不碰。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class InterruptRequest:
    """暂停原因的最小描述，必须可 JSON 序列化（要进 Session 快照）。"""

    tool_call_id: str
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool_call_id": self.tool_call_id,
            "tool_name": self.tool_name,
            "arguments": dict(self.arguments),
            "reason": self.reason,
        }


__all__ = ["InterruptRequest"]
