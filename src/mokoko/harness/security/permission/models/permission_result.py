# -*- coding: UTF-8 -*-
"""一次权限判定的结果。"""

from __future__ import annotations

from dataclasses import dataclass

from mokoko.harness.security.permission.models.permission_decision import PermissionDecision


@dataclass(frozen=True)
class PermissionResult:
    """一次权限判定结果。"""

    decision: PermissionDecision
    reason: str = ""
    matched_rule: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.decision == PermissionDecision.ALLOW

    @property
    def needs_approval(self) -> bool:
        return self.decision == PermissionDecision.ASK

    @property
    def is_denied(self) -> bool:
        return self.decision == PermissionDecision.DENY


__all__ = ["PermissionResult"]
