# -*- coding: UTF-8 -*-
"""ASK 场景下交给宿主/用户审批的请求。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class ApprovalRequest:
    """一次工具审批请求。"""

    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    tool_call: Any = None
    session_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


__all__ = ["ApprovalRequest"]
