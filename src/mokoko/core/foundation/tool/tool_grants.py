# -*- coding: UTF-8 -*-
"""一次性的「工具调用通行证」。

恢复中断时不能让权限 Hook 再问一遍：调用方刚刚已经批准过了。
做法是给**具体某个 tool_call_id** 发一张一次性通行证：

1. ``resume()`` 执行前 ``grant_tool_calls()`` 写入；
2. ``ToolPermissionHook`` 在 ASK 分支 ``consume_tool_grant()`` 取用；
3. 取用即删除，所以只对这一次调用有效，不会变成永久放行。

这比"直接改 auto-confirm"安全：auto-confirm 是按工具名长期生效的，
而通行证只对这一次 tool_call 生效。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

TOOL_GRANT_KEY = "__tool_call_grants__"


def grant_tool_calls(session: Any, call_ids: Iterable[str]) -> None:
    """登记若干待放行的工具调用（幂等）。"""
    if session is None:
        return
    grants = dict(session.get_state(TOOL_GRANT_KEY) or {})
    for call_id in call_ids:
        grants[str(call_id)] = True
    session.update_state({TOOL_GRANT_KEY: grants})


def consume_tool_grant(session: Any, call_id: Optional[str]) -> bool:
    """取用并作废一张通行证；没有就返回 False。"""
    if session is None or not call_id:
        return False
    grants = dict(session.get_state(TOOL_GRANT_KEY) or {})
    if not grants.pop(str(call_id), False):
        return False
    session.update_state({TOOL_GRANT_KEY: grants or None})
    return True


def pending_grants(session: Any) -> int:
    """还剩下几张通行证（测试/调试用）。"""
    if session is None:
        return 0
    return len(session.get_state(TOOL_GRANT_KEY) or {})


__all__ = [
    "TOOL_GRANT_KEY",
    "grant_tool_calls",
    "consume_tool_grant",
    "pending_grants",
]
