# -*- coding: UTF-8 -*-
"""会话级的「这个工具以后别再问」状态。

放在 foundation 是因为两边都要用：

- ``ToolPermissionHook`` 读它（ASK 时先查）；
- ``ReActAgent.resume()`` 写它（``InterruptAnswer(remember=True)``）。

键名沿用原来的 ``permission_auto_confirm``，快照兼容。
"""

from __future__ import annotations

from typing import Any

AUTO_CONFIRM_KEY = "permission_auto_confirm"


def is_tool_remembered(
        session: Any,
        tool_name: str,
        key: str = AUTO_CONFIRM_KEY,
) -> bool:
    if session is None or not tool_name:
        return False
    state = session.get_state(key) or {}
    return isinstance(state, dict) and bool(state.get(tool_name))


def remember_tool(
        session: Any,
        tool_name: str,
        key: str = AUTO_CONFIRM_KEY,
) -> None:
    if session is None or not tool_name:
        return
    state = dict(session.get_state(key) or {})
    state[tool_name] = True
    session.update_state({key: state})


def forget_tools(session: Any, key: str = AUTO_CONFIRM_KEY) -> None:
    """清空记住的规则（``/new`` 或测试用）。"""
    if session is None:
        return
    session.update_state({key: None})


__all__ = [
    "AUTO_CONFIRM_KEY",
    "is_tool_remembered",
    "remember_tool",
    "forget_tools",
]
