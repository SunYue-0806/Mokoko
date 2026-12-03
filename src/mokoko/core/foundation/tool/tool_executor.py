# -*- coding: UTF-8 -*-
"""工具调用执行器：把"模型给出的多个工具调用"安全地跑完。

参考 agent-core `AbilityManager` 的调度逻辑，保留最小粒度：

1. 结果顺序与输入一致；
2. 连续的 ``parallel_safe`` 调用并发执行，非并发调用是独占屏障；
3. 同一文件的调用（read_file / write_file / edit_file）按文件路径分 lane：
   - 不同文件之间并发；
   - 同一文件内部按调用顺序串行，避免同文件读写乱序；
4. 超时预算优先读 ``ToolCard.properties["resilience"]["timeout_s"]``，
   再交给工具自己的 ``get_call_timeout()``；声明为 None/非正数时用硬上限；
5. 只有 ``idempotent`` 工具、且异常属于"可重试"类型时才重试；
   参数错误、权限错误、业务失败都不重试；
6. 工具不存在、参数 JSON 损坏、超时、异常都转成 ``ToolResult(success=False)``，
   不影响同一批里的其他调用。
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from mokoko.core.foundation.tool.models import ToolCall, ToolHookContext, ToolResult
from mokoko.core.foundation.tool.tool import Tool
from mokoko.core.foundation.tool.tool_hook import ToolHook
from mokoko.core.foundation.tool.tool_interrupt import ToolInterrupt
from mokoko.core.foundation.tool.tool_registry import ToolRegistry

DEFAULT_TIMEOUT = 300.0
HARD_TIMEOUT = 3600.0
# 总尝试次数 = 1 + max_retries；默认最多 3 次，与 agent-core 的 rail 一致。
DEFAULT_MAX_RETRIES = 2
DEFAULT_MAX_CONCURRENCY = 4

# 这些工具的参数里有 file_path，需要按文件路径串行。
FILE_PATH_TOOL_NAMES = frozenset({"read_file", "write_file", "edit_file"})

# 参数/逻辑/权限错误：重试没有意义，甚至有害。
_NON_RETRYABLE_EXC_TYPES = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    PermissionError,
    FileNotFoundError,
    IsADirectoryError,
)
# 明确的传输/超时异常类型。
_RETRYABLE_EXC_TYPES = (
    TimeoutError,
    ConnectionResetError,
    BrokenPipeError,
    ConnectionAbortedError,
)
# 异常信息里出现这些标记，也视为可重试。
_RETRYABLE_MARKERS = (
    "timed out",
    "timeout",
    "connection reset",
    "connection aborted",
    "broken pipe",
    "stream closed",
    "session terminated",
    "closedresourceerror",
    "brokenresourceerror",
    "endofstream",
    "remoteprotocolerror",
    "not connected",
)


def _is_retryable_exception(exc: BaseException) -> bool:
    """只有传输/超时类异常值得重试；参数、权限、文件不存在等不重试。"""
    if isinstance(exc, _NON_RETRYABLE_EXC_TYPES):
        return False
    if isinstance(exc, _RETRYABLE_EXC_TYPES):
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _RETRYABLE_MARKERS)


class ToolExecutor:
    """按并发策略、文件资源和超时预算执行一批工具调用。"""

    def __init__(
            self,
            registry: ToolRegistry,
            *,
            default_timeout: float = DEFAULT_TIMEOUT,
            hard_timeout: float = HARD_TIMEOUT,
            max_retries: int = DEFAULT_MAX_RETRIES,
            max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
            hooks: Optional[Sequence[ToolHook]] = None,
    ):
        self.registry = registry
        self.default_timeout = max(0.1, float(default_timeout))
        self.hard_timeout = max(0.1, float(hard_timeout))
        self.max_retries = max(0, int(max_retries))
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))
        self._hooks: List[ToolHook] = list(hooks or [])

    # ---- hooks ---------------------------------------------------
    def set_hooks(self, hooks: Optional[Sequence[ToolHook]]) -> None:
        self._hooks = list(hooks or [])

    def add_hook(self, hook: ToolHook) -> None:
        self._hooks.append(hook)

    def clear_hooks(self) -> None:
        self._hooks.clear()

    @property
    def hooks(self) -> List[ToolHook]:
        return list(self._hooks)

    async def execute(
            self,
            calls: Sequence[Union[ToolCall, Mapping[str, Any]]],
            *,
            session: Any = None,
    ) -> List[ToolResult]:
        """执行一批调用，返回与输入顺序一致的结果列表。"""
        raw_calls = list(calls or [])
        normalized: List[Optional[ToolCall]] = []
        parse_errors: Dict[int, str] = {}

        for index, raw in enumerate(raw_calls):
            try:
                normalized.append(ToolCall.from_value(raw))
            except Exception as exc:
                normalized.append(None)
                parse_errors[index] = str(exc)

        results: List[Optional[ToolResult]] = [None] * len(raw_calls)
        batch: List[Tuple[int, ToolCall, Tool]] = []

        for index, call in enumerate(normalized):
            if call is None:
                if batch:
                    await self._run_parallel_batch(batch, results, session)
                    batch.clear()
                call_id, name = self._raw_identity(raw_calls[index])
                message = f"工具参数解析失败：{parse_errors[index]}"
                results[index] = ToolResult(
                    call_id=call_id,
                    name=name,
                    success=False,
                    content=message,
                    error=message,
                    attempts=0,
                )
                continue

            tool = self.registry.get(call.name)
            if tool is None:
                # 未知工具不参与并发，先清空当前批次，保持结果顺序。
                if batch:
                    await self._run_parallel_batch(batch, results, session)
                    batch.clear()
                results[index] = self._unknown(call)
            elif tool.is_parallel_safe():
                batch.append((index, call, tool))
            else:
                # 非并发工具是屏障：前面的并发批次先全部结束。
                if batch:
                    await self._run_parallel_batch(batch, results, session)
                    batch.clear()
                results[index] = await self._run_single_tool(call, tool, session=session)

        if batch:
            await self._run_parallel_batch(batch, results, session)
        return [result for result in results if result is not None]

    async def execute_one(
            self,
            call: Union[ToolCall, Mapping[str, Any]],
            *,
            session: Any = None,
    ) -> ToolResult:
        """执行单个调用，适合手动调试或 HITL 场景。"""
        try:
            value = ToolCall.from_value(call)
        except Exception as exc:
            call_id, name = self._raw_identity(call)
            message = f"工具参数解析失败：{exc}"
            return ToolResult(
                call_id=call_id,
                name=name,
                success=False,
                content=message,
                error=message,
                attempts=0,
            )

        tool = self.registry.get(value.name)
        if tool is None:
            return self._unknown(value)
        return await self._run_single_tool(value, tool, session=session)

    async def _run_parallel_batch(
            self,
            batch: List[Tuple[int, ToolCall, Tool]],
            results: List[Optional[ToolResult]],
            session: Any = None,
    ) -> None:
        """并发执行一批 parallel_safe 调用，同文件按 lane 串行。"""
        # 先把调用按资源分 lane：同一文件一个 lane，不同文件/普通工具各自独立。
        lanes: Dict[str, List[int]] = {}
        for position, (_, call, _) in enumerate(batch):
            key = self._resource_key(call) or f"independent:{position}"
            lanes.setdefault(key, []).append(position)

        async def run_lane(positions: List[int]) -> List[Tuple[int, ToolResult]]:
            lane_results: List[Tuple[int, ToolResult]] = []
            for position in positions:
                index, call, tool = batch[position]
                lane_results.append((index, await self._run_single_tool(call, tool, session=session)))
            return lane_results

        lane_results = await asyncio.gather(
            *(run_lane(positions) for positions in lanes.values())
        )
        for lane in lane_results:
            for index, result in lane:
                results[index] = result

    def _resource_key(self, call: ToolCall) -> Optional[str]:
        """文件工具按 file_path 分 lane；其他工具返回 None，完全并发。"""
        if call.name not in FILE_PATH_TOOL_NAMES:
            return None
        file_path = call.arguments.get("file_path")
        if not isinstance(file_path, str) or not file_path.strip():
            return None
        normalized = os.path.normcase(
            os.path.abspath(os.path.expanduser(file_path.strip()))
        )
        return f"file:{normalized}"

    async def _run_single_tool(self, call: ToolCall, tool: Tool, session: Any = None) -> ToolResult:
        """带 Hook 的单次调用：before → 执行/重试 → after。"""
        hook_context = ToolHookContext(
            tool_call=call,
            tool=tool,
            arguments=dict(call.arguments),
            session=session,
        )

        for hook in self._hooks:
            try:
                allowed = await hook.before_tool_call(hook_context)
            except ToolInterrupt:
                # 中断是控制流，不是失败：必须原样穿透到 Agent。
                raise
            except Exception as exc:
                message = f"工具 Hook 执行失败：{exc}"
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    success=False,
                    content=message,
                    error=message,
                    attempts=0,
                )
            if allowed is False or hook_context.denied:
                message = hook_context.deny_message or f"工具调用被拒绝：{call.name}"
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    success=False,
                    content=message,
                    error=message,
                    attempts=0,
                )

        # 允许 Hook 改写参数；写回 call 后执行器使用新的参数。
        call.arguments = dict(hook_context.arguments)
        result = await self._execute_with_retry(call, tool)
        hook_context.result = result

        for hook in self._hooks:
            try:
                await hook.after_tool_call(hook_context)
            except Exception as exc:
                # after hook 不应吞掉真正的工具结果；记录到 extra 便于排查。
                hook_context.extra.setdefault("after_hook_errors", []).append(str(exc))

        return hook_context.result or result

    async def _execute_with_retry(self, call: ToolCall, tool: Tool) -> ToolResult:
        """原有执行逻辑：超时、异常、可重试退避。"""
        started = time.monotonic()
        max_attempts = 1 + (self.max_retries if tool.card.idempotent else 0)
        last_error = ""
        attempt = 0

        while attempt < max_attempts:
            attempt += 1
            timeout = self._timeout_for(tool, call.arguments)
            retryable = False
            try:
                async with self._semaphore:
                    output = await asyncio.wait_for(
                        tool.invoke(dict(call.arguments)),
                        timeout=timeout,
                    )
                content = self._render(tool, output)
                success = bool(getattr(output, "success", True))
                error = None if success else (getattr(output, "error", None) or "工具返回失败")
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    success=success,
                    content=content,
                    error=error,
                    attempts=attempt,
                    elapsed=time.monotonic() - started,
                )
            except asyncio.CancelledError:
                raise
            except ToolInterrupt:
                # 工具自己也可以主动要求人工确认（例如危险命令）。
                raise
            except asyncio.TimeoutError:
                last_error = f"工具执行超时（{timeout:g} 秒）"
                retryable = True
            except Exception as exc:
                last_error = f"工具执行失败：{exc}"
                retryable = _is_retryable_exception(exc)

            if not retryable or attempt >= max_attempts:
                break
            # 只对可重试异常、且还有预算时退避重试。
            await asyncio.sleep(min(0.5, 0.1 * attempt))

        return ToolResult(
            call_id=call.id,
            name=call.name,
            success=False,
            content=last_error,
            error=last_error,
            attempts=attempt,
            elapsed=time.monotonic() - started,
        )

    def _card_timeout(self, tool: Tool) -> float:
        """卡片声明的超时优先：properties['resilience']['timeout_s']。

        - 未声明：用 default_timeout；
        - 声明为正数：用该值；
        - 声明为 None/非正数：视为"豁免"，用 hard_timeout 兜底，避免挂死。
        """
        properties = getattr(tool.card, "properties", None)
        if not isinstance(properties, dict):
            return self.default_timeout
        resilience = properties.get("resilience")
        if not isinstance(resilience, dict):
            return self.default_timeout

        declared = resilience.get("timeout_s", "unset")
        if declared == "unset":
            return self.default_timeout
        if declared is None:
            return self.hard_timeout
        try:
            value = float(declared)
        except (TypeError, ValueError):
            return self.default_timeout
        return value if value > 0 else self.hard_timeout

    def _timeout_for(self, tool: Tool, arguments: Dict[str, Any]) -> float:
        """卡片预算 → 工具自己的 get_call_timeout() → 最终值。"""
        budget = self._card_timeout(tool)
        getter = getattr(tool, "get_call_timeout", None)
        if getter is not None:
            try:
                budget = float(getter(dict(arguments), default_timeout=budget))
            except Exception:
                pass
        return max(0.1, budget)

    @staticmethod
    def _render(tool: Tool, output: Any) -> str:
        try:
            return tool.render_for_llm(output)
        except Exception:
            return str(output)

    @staticmethod
    def _raw_identity(raw: Any) -> Tuple[str, str]:
        if isinstance(raw, ToolCall):
            return raw.id, raw.name
        if isinstance(raw, Mapping):
            return str(raw.get("id") or ""), str(raw.get("name") or "")
        return "", ""

    @staticmethod
    def _unknown(call: ToolCall) -> ToolResult:
        message = f"工具不存在：{call.name or '(未命名)'}"
        return ToolResult(
            call_id=call.id,
            name=call.name,
            success=False,
            content=message,
            error=message,
            attempts=0,
            elapsed=0.0,
        )


__all__ = ["ToolCall", "ToolResult", "ToolExecutor"]
