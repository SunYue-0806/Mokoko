# -*- coding: UTF-8 -*-
"""工具调用权限决策。"""

from __future__ import annotations

from enum import Enum


class PermissionDecision(str, Enum):
    """工具调用权限决策。"""

    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


__all__ = ["PermissionDecision"]
