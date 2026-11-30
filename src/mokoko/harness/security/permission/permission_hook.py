# -*- coding: UTF-8 -*-
"""轻量权限 Hook：按工具名白名单/黑名单/回调直接放行或拒绝。"""

from __future__ import annotations

from typing import Callable, Optional, Set

from mokoko.core.foundation.tool.tool_hook import ToolHook
from mokoko.core.foundation.tool.models import ToolHookContext


class PermissionHook(ToolHook):
    """简单权限检查。"""

    def __init__(
            self,
            allow: Optional[Callable[[str], bool]] = None,
            *,
            allow_tools: Optional[Set[str]] = None,
            deny_tools: Optional[Set[str]] = None,
            deny_message: str = "",
    ):
        self.allow = allow
        self.allow_tools = set(allow_tools) if allow_tools is not None else None
        self.deny_tools = set(deny_tools or ())
        self.deny_message = deny_message

    def is_allowed(self, tool_name: str) -> bool:
        if self.allow is not None and not self.allow(tool_name):
            return False
        if self.allow_tools is not None and tool_name not in self.allow_tools:
            return False
        if tool_name in self.deny_tools:
            return False
        return True

    async def before_tool_call(self, ctx: ToolHookContext) -> bool:
        if not self.is_allowed(ctx.tool_name):
            message = self.deny_message or f"工具调用被拒绝：{ctx.tool_name}"
            ctx.deny(message)
            return False
        return True


__all__ = ["PermissionHook"]
