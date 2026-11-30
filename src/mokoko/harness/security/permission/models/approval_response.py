# -*- coding: UTF-8 -*-
"""宿主对审批请求的响应。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ApprovalResponse:
    """用户/宿主对工具审批的响应。"""

    approved: bool
    remember: bool = False
    feedback: str = ""


__all__ = ["ApprovalResponse"]
