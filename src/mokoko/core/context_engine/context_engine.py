# -*- coding: UTF-8 -*-
"""上下文引擎：窗口、处理器、压缩、offload、用量和状态。

功能对齐 agent-core 的主干：

- 按 session/context 维护 Context 池；
- 在模型调用前构建 ContextWindow；
- 处理器管道（工具结果预算/窗口、微压缩、摘要、offload）；
- 压缩与 model context overflow 恢复；
- token 计数、按类别用量报告；
- ContextWindow 变化检测、窗口 mutator；
- context 状态保存/恢复（写入 Session state）。
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from mokoko.core.context_engine.compression import (
    build_compressed_messages,
    compress_messages,
    is_context_overflow_error,
)
from mokoko.core.context_engine.config import ContextEngineConfig
from mokoko.core.context_engine.content import sanitize_message
from mokoko.core.context_engine.context import SessionModelContext
from mokoko.core.context_engine.debug import write_context_debug
from mokoko.core.context_engine.offload import OffloadStore
from mokoko.core.context_engine.processor import (
    ContextProcessor,
    ContextProcessorContext,
    MessageOffloader,
    MicroCompactProcessor,
    ToolResultBudgetProcessor,
    ToolResultWindowProcessor,
    create_processor,
    default_summarizer,
    register_processor as _register_processor,
)
from mokoko.core.context_engine.token import (
    TokenCounter,
    count_message,
    count_tools,
    select_token_counter,
)
from mokoko.core.context_engine.models import (
    ContextStats,
    ContextUsageReport,
    ContextWindow,
)
from mokoko.core.foundation.llm import BaseMessage, UserMessage


class ContextEngine:
    """上下文窗口、处理器链和 Context 池。"""

    def __init__(
            self,
            config: Optional[ContextEngineConfig] = None,
            token_counter: Optional[TokenCounter] = None,
            workspace: Optional[Any] = None,
            summarizer: Optional[Callable[[Sequence[BaseMessage]], str]] = None,
            processors: Optional[Sequence[ContextProcessor]] = None,
    ):
        self.config = config or ContextEngineConfig()
        self.token_counter = token_counter or select_token_counter(self.config)
        self.workspace = Path(workspace) if workspace else None
        self.summarizer = summarizer or default_summarizer
        self._offload_store: Optional[OffloadStore] = None
        self._context_pool: Dict[str, SessionModelContext] = {}
        self._window_mutators: List[Callable[..., ContextWindow]] = []
        self._processors = self._build_processors()
        for processor in processors or []:
            self.register_processor_instance(processor)

    # ---- processor / mutator registration ------------------------
    @classmethod
    def register_processor(cls, name: Optional[str] = None):
        """注册自定义 ContextProcessor。"""
        return _register_processor(name)

    def register_processor_instance(self, processor: ContextProcessor) -> None:
        processor.bind(self)
        self._processors.append(processor)

    def register_window_mutator(self, mutator: Callable[..., ContextWindow]) -> None:
        self._window_mutators.append(mutator)

    def clear_window_mutators(self) -> None:
        self._window_mutators.clear()

    # ---- window building ----------------------------------------
    def build_window(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            system_messages: Optional[Sequence[BaseMessage]] = None,
            processors: Optional[Sequence[ContextProcessor]] = None,
            context: Any = None,
    ) -> ContextWindow:
        """构建模型窗口：基础裁剪 → 处理器 → mutator → 统计。"""
        source = [sanitize_message(message) for message in (messages or [])]
        systems, conversation, dropped, truncated = self._base_trim(
            source, tools=tools, system_messages=system_messages,
        )
        window = ContextWindow(
            system_messages=systems,
            context_messages=conversation,
            tools=list(tools or []),
        )

        processor_context = ContextProcessorContext(
            config=self.config,
            context_id=getattr(context, "context_id", lambda: None)(),
            session_id=getattr(context, "session_id", lambda: None)(),
        )
        for processor in (self._processors if processors is None else processors):
            if processor is None:
                continue
            processed = processor.process(list(window.context_messages), processor_context)
            if processed is None:
                continue
            systems = list(window.system_messages)
            conversation = []
            for message in processed:
                if message.role == "system":
                    systems.append(message)
                else:
                    conversation.append(message)
            window = window.model_copy(update={
                "system_messages": systems,
                "context_messages": conversation,
            })

        for mutator in self._window_mutators:
            result = mutator(context, window)
            if result is None:
                continue
            if inspect.isawaitable(result):
                raise TypeError("同步 build_window 不支持 async window mutator")
            window = result

        window = self._finalize(window, dropped_messages=dropped,
                                truncated_tool_results=truncated)
        if self.config.enable_context_debug:
            self._write_debug(window, context)
        return window

    async def get_context_window(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            system_messages: Optional[Sequence[BaseMessage]] = None,
            **kwargs: Any,
    ) -> ContextWindow:
        return self.build_window(
            messages,
            tools=tools,
            system_messages=system_messages,
            **kwargs,
        )

    def build_compressed_window(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> ContextWindow:
        """构建一个更激进的压缩窗口，用于模型 context overflow 后重试。"""
        compressed = build_compressed_messages(
            messages,
            keep_recent_rounds=self.config.compression_keep_recent_rounds,
        )
        return self.build_window(compressed, tools=tools)

    def estimate_tokens(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> int:
        systems = [m for m in messages if m.role == "system"]
        conversation = [m for m in messages if m.role != "system"]
        total = count_tools(self.token_counter, tools)
        total += sum(count_message(self.token_counter, m) for m in systems)
        total += sum(count_message(self.token_counter, m) for m in conversation)
        return total

    def build_usage_report(self, window: ContextWindow) -> ContextUsageReport:
        return window.usage

    def update_model_context(
            self,
            model_name: Optional[str] = None,
            context_window_tokens: Optional[int] = None,
            token_counter: Optional[TokenCounter] = None,
    ) -> None:
        """切换模型相关配置：更新 tokenizer 与窗口大小。"""
        if model_name is not None:
            self.config.model_name = model_name
        if context_window_tokens is not None:
            self.config.context_window_tokens = context_window_tokens
        self.token_counter = token_counter or select_token_counter(self.config)

    def rebind_model(
            self,
            model_name: str,
            context_window_tokens: Optional[int] = None,
            token_counter: Optional[TokenCounter] = None,
    ) -> None:
        self.update_model_context(model_name, context_window_tokens, token_counter)

    # ---- context pool -------------------------------------------
    def create_context(
            self,
            context_id: str = "default",
            session: Any = None,
            history_messages: Optional[List[BaseMessage]] = None,
            processors: Optional[Sequence[ContextProcessor]] = None,
    ) -> SessionModelContext:
        key = self._context_key(session, context_id)
        existing = self._context_pool.get(key)
        if existing is not None:
            return existing

        context = SessionModelContext(self, session=session,
                                      context_id=context_id, processors=processors)
        if history_messages:
            context.set_messages(history_messages)
        elif session is not None:
            states = session.get_state("context") or {}
            if context_id in states:
                context.load_state(states[context_id])
        self._context_pool[key] = context
        return context

    def get_context(
            self,
            context_id: str = "default",
            session: Any = None,
    ) -> Optional[SessionModelContext]:
        return self._context_pool.get(self._context_key(session, context_id))

    def get_or_create_context(
            self,
            context_id: str = "default",
            session: Any = None,
            **kwargs: Any,
    ) -> SessionModelContext:
        context = self.get_context(context_id, session)
        if context is not None:
            return context
        return self.create_context(context_id=context_id, session=session, **kwargs)

    def list_context_ids(self, session_id: str) -> List[str]:
        return [
            context.context_id()
            for context in self._context_pool.values()
            if context.session_id() == session_id
        ]

    def clear_context(
            self,
            context_id: Optional[str] = None,
            session_id: Optional[str] = None,
    ) -> int:
        if context_id is None and session_id is None:
            count = len(self._context_pool)
            self._context_pool.clear()
            return count

        keys = []
        for key, context in self._context_pool.items():
            if session_id is not None and context.session_id() != session_id:
                continue
            if context_id is not None and context.context_id() != context_id:
                continue
            keys.append(key)
        for key in keys:
            del self._context_pool[key]
        return len(keys)

    async def save_contexts(
            self,
            session: Any,
            context_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if session is None:
            return {}
        selected = {
            context.context_id(): context
            for context in self._context_pool.values()
            if context.session_id() == session.get_session_id()
        }
        if context_ids is not None:
            selected = {
                context_id: selected[context_id]
                for context_id in context_ids
                if context_id in selected
            }
        states = {context_id: context.save_state() for context_id, context in selected.items()}
        session.update_state({"context": states})
        return states

    # ---- compression / recovery ---------------------------------
    async def compress_context(
            self,
            context_id: str = "default",
            session: Any = None,
            **kwargs: Any,
    ) -> Dict[str, Any]:
        context = self.get_or_create_context(context_id, session)
        result = context.compress(trigger=kwargs.get("compression_trigger"))
        return {"result": result}

    async def recover_from_model_exception(
            self,
            *,
            context_id: str = "default",
            session: Any = None,
            exception: Optional[Exception] = None,
            streaming: bool = False,
            stream_chunks_emitted: int = 0,
            **kwargs: Any,
    ) -> bool:
        if exception is None or not self.is_context_overflow_error(exception):
            return False
        if streaming and stream_chunks_emitted > 0:
            return False
        context = self.get_context(context_id, session)
        if context is None:
            return False
        return context.compress(trigger="model_context_overflow") == "compressed"

    @classmethod
    def is_context_overflow_error(cls, exception: Exception) -> bool:
        return is_context_overflow_error(exception)

    def compress_messages(
            self,
            messages: Sequence[BaseMessage],
            strategy: Optional[str] = None,
            keep_recent_rounds: Optional[int] = None,
    ) -> tuple[List[BaseMessage], bool]:
        """按配置压缩消息；返回 (新消息, 是否变化)。"""
        return compress_messages(
            messages,
            strategy=strategy or self.config.compression_strategy,
            keep_recent_rounds=(
                self.config.compression_keep_recent_rounds
                if keep_recent_rounds is None else keep_recent_rounds
            ),
            summarizer=self.summarizer,
        )

    # ---- offload ------------------------------------------------
    @property
    def offload_store(self) -> OffloadStore:
        if self._offload_store is None:
            directory = self.config.offload_dir
            if directory is None and self.workspace is not None:
                directory = self.workspace / "context_offload"
            self._offload_store = OffloadStore(directory)
        return self._offload_store

    def reload(self, handle: str) -> Optional[str]:
        """按 handle / 文件名 / 绝对路径取回 offload 内容。"""
        content = self.offload_store.reload(handle)
        if content is not None:
            return content

        candidates = [Path(handle)]
        if self.config.offload_dir:
            candidates.append(Path(self.config.offload_dir) / handle)
            candidates.append(Path(self.config.offload_dir) / f"{handle}.txt")
        if self.workspace is not None:
            base = self.workspace / "context_offload"
            candidates.append(base / handle)
            candidates.append(base / f"{handle}.txt")
        for path in candidates:
            try:
                if path.is_file():
                    return path.read_text(encoding="utf-8")
            except OSError:
                continue
        return None

    # ---- internal ------------------------------------------------
    def _build_processors(self) -> List[ContextProcessor]:
        processors: List[ContextProcessor] = []
        if self.config.tool_result_budget_tokens:
            processors.append(ToolResultBudgetProcessor(
                max_tokens=self.config.tool_result_budget_tokens,
                chars_per_token=self.config.chars_per_token,
            ))
        if self.config.recent_tool_result_num:
            processors.append(ToolResultWindowProcessor(
                keep_last=self.config.recent_tool_result_num,
            ))
        if self.config.micro_compact_max_chars:
            processors.append(MicroCompactProcessor(
                max_chars=self.config.micro_compact_max_chars,
            ))
        if self.config.enable_offload:
            directory = self.config.offload_dir
            if directory is None and self.workspace is not None:
                directory = str(self.workspace / "context_offload")
            processors.append(MessageOffloader(
                directory=directory,
                threshold_chars=self.config.offload_min_chars,
                keep_recent=self.config.offload_keep_recent,
            ))

        for name, config in self.config.processors:
            config = dict(config or {})
            if name in {
                "message_summary_offloader", "dialogue_compressor",
                "round_level_compressor", "full_compact",
                "current_round_compressor",
            } and "summarizer" not in config:
                config["summarizer"] = self.summarizer
            processors.append(create_processor(name, config))

        for processor in processors:
            processor.bind(self)
        return processors

    def _base_trim(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]],
            system_messages: Optional[Sequence[BaseMessage]],
    ) -> tuple[List[BaseMessage], List[BaseMessage], int, int]:
        systems = list(system_messages) if system_messages is not None else [
            message for message in messages if message.role == "system"
        ]
        conversation = [message for message in messages if message.role != "system"]
        conversation, truncated = self._truncate_tool_results(conversation)
        groups = self._group_rounds(conversation)
        dropped = 0

        if self.config.default_window_round_num and len(groups) > self.config.default_window_round_num:
            removed = groups[:-self.config.default_window_round_num]
            dropped += sum(len(group) for group in removed)
            groups = groups[-self.config.default_window_round_num:]

        for limit in (
                self.config.default_window_message_num,
                self.config.max_context_message_num,
        ):
            if not limit:
                continue
            while len(groups) > 1 and sum(len(group) for group in groups) > limit:
                dropped += len(groups.pop(0))

        if self.config.max_tokens:
            while len(groups) > 1:
                current = self._flatten(groups)
                if self.estimate_tokens([*systems, *current], tools) <= self.config.max_tokens:
                    break
                dropped += len(groups.pop(0))

        return systems, self._flatten(groups), dropped, truncated

    def _finalize(
            self,
            window: ContextWindow,
            *,
            dropped_messages: int,
            truncated_tool_results: int,
    ) -> ContextWindow:
        systems = [sanitize_message(message) for message in window.system_messages]
        context = [sanitize_message(message) for message in window.context_messages]

        system_tokens = sum(count_message(self.token_counter, m) for m in systems)
        tool_result_tokens = sum(
            count_message(self.token_counter, m)
            for m in context if m.role == "tool"
        )
        history_tokens = sum(
            count_message(self.token_counter, m)
            for m in context if m.role != "tool"
        )
        context_tokens = history_tokens + tool_result_tokens
        tools_tokens = count_tools(self.token_counter, window.tools)
        tool_tokens = tools_tokens + tool_result_tokens
        estimated_tokens = system_tokens + history_tokens + tool_tokens

        offloaded = sum(
            1 for m in [*systems, *context]
            if "[offloaded:" in m.content_text()
        )
        compressed = sum(
            1 for m in [*systems, *context]
            if any(mark in m.content_text() for mark in (
                "[工具结果已压缩]", "[较早的工具结果已省略]",
                "[之前的对话摘要]", "内容已压缩", "[工具结果已省略]",
            ))
        )
        stats = ContextStats(
            message_count=len(systems) + len(context),
            estimated_tokens=estimated_tokens,
            system_tokens=system_tokens,
            history_tokens=history_tokens,
            context_tokens=context_tokens,
            tool_tokens=tool_tokens,
            tool_result_tokens=tool_result_tokens,
            dropped_messages=dropped_messages,
            truncated_tool_results=truncated_tool_results,
            offloaded_messages=offloaded,
            compressed_messages=compressed,
        )
        usage = ContextUsageReport(
            total_tokens=stats.estimated_tokens,
            system_tokens=system_tokens,
            context_tokens=context_tokens,
            tool_tokens=tool_tokens,
            message_count=stats.message_count,
            context_window_tokens=self.config.context_window_tokens,
        )
        return window.model_copy(update={
            "system_messages": systems,
            "context_messages": context,
            "statistic": stats,
            "usage": usage,
        })

    def _truncate_tool_results(
            self,
            messages: Sequence[BaseMessage],
    ) -> tuple[List[BaseMessage], int]:
        limit = self.config.tool_result_max_chars
        if limit <= 0:
            return list(messages), 0
        result: List[BaseMessage] = []
        truncated = 0
        for message in messages:
            if message.role == "tool":
                text = message.content_text()
                if len(text) > limit:
                    message = message.model_copy(update={
                        "content": (
                            f"{text[:limit]}\n"
                            f"…（工具结果已截断，原长度 {len(text)} 字符）"
                        ),
                    })
                    truncated += 1
            result.append(message)
        return result, truncated

    def _summarize(self, messages: Sequence[BaseMessage]) -> str:
        try:
            return self.summarizer(messages)
        except Exception:
            return default_summarizer(messages)

    @staticmethod
    def _group_rounds(messages: Sequence[BaseMessage]) -> List[List[BaseMessage]]:
        groups: List[List[BaseMessage]] = []
        current: List[BaseMessage] = []
        for message in messages:
            if isinstance(message, UserMessage):
                if current:
                    groups.append(current)
                current = [message]
            else:
                current.append(message)
        if current:
            groups.append(current)
        return groups

    @staticmethod
    def _flatten(groups: Sequence[Sequence[BaseMessage]]) -> List[BaseMessage]:
        return [message for group in groups for message in group]

    @staticmethod
    def _context_key(session: Any, context_id: str) -> str:
        session_id = session.get_session_id() if session is not None else "default"
        return f"{session_id}:{context_id}"

    def _write_debug(self, window: ContextWindow, context: Any) -> None:
        if not self.config.enable_context_debug:
            return
        directory = self.config.context_debug_dir
        if directory is None and self.workspace is not None:
            directory = str(self.workspace / "context_debug")
        context_id = getattr(context, "context_id", lambda: None)()
        write_context_debug(window, context_id, directory)


__all__ = ["ContextEngine"]
