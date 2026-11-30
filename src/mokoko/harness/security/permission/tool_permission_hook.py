# -*- coding: UTF-8 -*-
"""ALLOW / ASK / DENY 权限 Hook。"""

from __future__ import annotations

import inspect
from typing import Any, Awaitable, Callable, Optional, Union

from mokoko.core.foundation.tool.tool_hook import ToolHook
from mokoko.core.foundation.tool.models import ToolHookContext
from mokoko.harness.security.permission.models import (
    ApprovalRequest,
    ApprovalResponse,
    PermissionDecision,
)
from mokoko.harness.security.permission.permission_engine import PermissionEngine

PERMISSION_AUTO_CONFIRM_KEY = "permission_auto_confirm"

ApprovalHandler = Callable[
    [ApprovalRequest],
    Union[ApprovalResponse, Awaitable[ApprovalResponse]],
]


class ToolPermissionHook(ToolHook):
    """ALLOW / ASK / DENY 权限 Hook。

    - ALLOW：直接执行；
    - DENY：拒绝，不执行；
    - ASK：先查 Session auto-confirm，再调用 ``approval_handler``；
      没有审批回调时按拒绝处理（fail closed）。
    """

    def __init__(
            self,
            engine: PermissionEngine,
            approval_handler: Optional[ApprovalHandler] = None,
            *,
            auto_confirm_key: str = PERMISSION_AUTO_CONFIRM_KEY,
            enable_session_remember: bool = True,
    ):
        self.engine = engine
        self.approval_handler = approval_handler
        self.auto_confirm_key = auto_confirm_key
        self.enable_session_remember = enable_session_remember

    async def before_tool_call(self, ctx: ToolHookContext) -> bool:
        result = self.engine.check(ctx.tool_name, ctx.arguments)

        if result.decision == PermissionDecision.ALLOW:
            return True

        if result.decision == PermissionDecision.DENY:
            ctx.deny(f"工具调用被拒绝：{result.reason or ctx.tool_name}")
            return False

        if self._is_auto_confirmed(ctx):
            return True

        if self.approval_handler is None:
            ctx.deny(
                f"工具 {ctx.tool_name} 需要用户审批，但当前没有审批回调"
            )
            return False

        request = ApprovalRequest(
            tool_name=ctx.tool_name,
            arguments=dict(ctx.arguments),
            reason=result.reason or "该工具调用需要用户确认",
            tool_call=ctx.tool_call,
            session_id=self._session_id(ctx),
        )
        response = self.approval_handler(request)
        if inspect.isawaitable(response):
            response = await response
        response = self._coerce_response(response)

        if not response.approved:
            ctx.deny(response.feedback or f"用户拒绝了工具调用：{ctx.tool_name}")
            return False

        if response.remember and self.enable_session_remember:
            self._remember(ctx)
        return True

    @staticmethod
    def _coerce_response(response: Any) -> ApprovalResponse:
        if isinstance(response, ApprovalResponse):
            return response
        if isinstance(response, dict):
            return ApprovalResponse(
                approved=bool(response.get("approved")),
                remember=bool(response.get("remember")),
                feedback=str(response.get("feedback") or ""),
            )
        return ApprovalResponse(approved=bool(response))

    @staticmethod
    def _session_id(ctx: ToolHookContext) -> Optional[str]:
        session = getattr(ctx, "session", None)
        if session is None:
            return None
        getter = getattr(session, "get_session_id", None)
        return getter() if callable(getter) else None

    def _is_auto_confirmed(self, ctx: ToolHookContext) -> bool:
        session = getattr(ctx, "session", None)
        if session is None:
            return False
        state = session.get_state(self.auto_confirm_key) or {}
        return isinstance(state, dict) and bool(state.get(ctx.tool_name))

    def _remember(self, ctx: ToolHookContext) -> None:
        session = getattr(ctx, "session", None)
        if session is None:
            return
        state = session.get_state(self.auto_confirm_key) or {}
        state = dict(state) if isinstance(state, dict) else {}
        state[ctx.tool_name] = True
        session.update_state({self.auto_confirm_key: state})


__all__ = [
    "PERMISSION_AUTO_CONFIRM_KEY",
    "ApprovalHandler",
    "ToolPermissionHook",
]
