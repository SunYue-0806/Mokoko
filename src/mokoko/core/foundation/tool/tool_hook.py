# -*- coding: UTF-8 -*-
"""工具执行 Hook 基类。

- ``before_tool_call``：执行前检查/改写参数；返回 False 或调用 ``deny()``
  可以拒绝执行；
- ``after_tool_call``：执行后读取/改写结果。
"""

from __future__ import annotations

from typing import Optional

from mokoko.core.foundation.tool.models import ToolHookContext


class ToolHook:
    """工具 Hook 基类；两个方法都可以按需重写。"""

    async def before_tool_call(self, ctx: ToolHookContext) -> Optional[bool]:
        """返回 False 表示拒绝执行；返回 None/True 表示放行。"""
        return True

    async def after_tool_call(self, ctx: ToolHookContext) -> None:
        """执行后回调；可以修改 ``ctx.result``。"""
        return None


__all__ = ["ToolHook"]
