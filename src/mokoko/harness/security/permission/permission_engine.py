# -*- coding: UTF-8 -*-
"""纯权限判定引擎。

不做 I/O、不弹窗、不读 Session；只根据规则返回 ALLOW / ASK / DENY。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Mapping, Optional, Union

from mokoko.harness.security.permission.models import PermissionDecision, PermissionResult

RuleValue = Union[
    PermissionDecision,
    str,
    PermissionResult,
    Callable[[str, Dict[str, Any]], Any],
]


class PermissionEngine:
    """按工具名/参数返回权限决策。"""

    def __init__(
            self,
            rules: Optional[Mapping[str, RuleValue]] = None,
            default: Union[PermissionDecision, str] = PermissionDecision.ASK,
    ):
        self.rules: Dict[str, RuleValue] = dict(rules or {})
        self.default = (
            default if isinstance(default, PermissionDecision)
            else PermissionDecision(str(default))
        )

    def check(
            self,
            tool_name: str,
            arguments: Optional[Dict[str, Any]] = None,
    ) -> PermissionResult:
        arguments = dict(arguments or {})
        value = self.rules.get(tool_name)
        matched_rule = tool_name
        if value is None:
            value = self.rules.get("*")
            matched_rule = "default" if value is None else "*"

        if callable(value):
            value = value(tool_name, arguments)

        if isinstance(value, PermissionResult):
            return value

        if value is None:
            decision = self.default
        elif isinstance(value, PermissionDecision):
            decision = value
        else:
            try:
                decision = PermissionDecision(str(value))
            except ValueError:
                decision = self.default

        return PermissionResult(decision=decision, matched_rule=matched_rule)


__all__ = ["PermissionEngine"]
