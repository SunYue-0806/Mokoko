# -*- coding: UTF-8 -*-
"""上下文处理器与压缩器。

处理器接收消息列表，返回处理后的消息列表；ContextEngine 负责把它们
套到 ContextWindow 上。覆盖工具结果预算/窗口、微压缩、摘要、offload 等。
"""

from __future__ import annotations

import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Type

from mokoko.core.context_engine.models import ContextProcessorContext
from mokoko.core.foundation.llm import (
    BaseMessage,
    SystemMessage,
    ToolMessage,
)

Summarizer = Callable[[Sequence[BaseMessage]], str]

PROCESSOR_REGISTRY: Dict[str, Type["ContextProcessor"]] = {}


def register_processor(name: Optional[str] = None):
    """注册处理器类。"""

    def decorator(cls: Type["ContextProcessor"]) -> Type["ContextProcessor"]:
        key = name or cls.name
        cls.name = key
        PROCESSOR_REGISTRY[key] = cls
        return cls

    return decorator


def create_processor(name: str, config: Optional[Dict[str, Any]] = None) -> "ContextProcessor":
    cls = PROCESSOR_REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"未注册的上下文处理器：{name}")
    return cls(**(config or {}))


def default_summarizer(messages: Sequence[BaseMessage], max_chars: int = 2000) -> str:
    parts = [
        message.content_text().strip()
        for message in messages
        if message.content_text().strip()
    ]
    text = "；".join(parts)
    if len(text) > max_chars:
        text = text[:max_chars] + "…"
    return text


def _groups(messages: Sequence[BaseMessage]) -> List[List[BaseMessage]]:
    groups: List[List[BaseMessage]] = []
    current: List[BaseMessage] = []
    for message in messages:
        if message.role == "user":
            if current:
                groups.append(current)
            current = [message]
        else:
            current.append(message)
    if current:
        groups.append(current)
    return groups


def _flatten(groups: Sequence[Sequence[BaseMessage]]) -> List[BaseMessage]:
    return [message for group in groups for message in group]


def _replace_content(message: BaseMessage, content: str) -> BaseMessage:
    return message.model_copy(update={"content": content})


class ContextProcessor(ABC):
    """上下文处理器基类。"""

    name = "context_processor"

    def __init__(self) -> None:
        self.engine: Any = None

    def bind(self, engine: Any) -> None:
        self.engine = engine

    @abstractmethod
    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        raise NotImplementedError


@register_processor("tool_result_budget")
class ToolResultBudgetProcessor(ContextProcessor):
    """控制工具结果预算：按总 token 或单条字符截断。"""

    def __init__(
            self,
            max_tokens: int = 2000,
            min_keep: int = 1,
            chars_per_token: int = 4,
            max_chars: Optional[int] = None,
    ):
        super().__init__()
        self.max_tokens = max(1, int(max_tokens))
        self.min_keep = max(0, int(min_keep))
        self.chars_per_token = max(1, int(chars_per_token))
        self.max_chars = max_chars

    def _tokens(self, message: BaseMessage) -> int:
        text = message.content_text()
        return max(1, (len(text) + self.chars_per_token - 1) // self.chars_per_token)

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        result = list(messages)

        if self.max_chars is not None:
            for index, message in enumerate(result):
                if message.role != "tool":
                    continue
                text = message.content_text()
                if len(text) > self.max_chars:
                    result[index] = _replace_content(
                        message,
                        text[:self.max_chars] + "\n…（工具结果已截断）",
                    )
            return result

        tool_indices = [i for i, m in enumerate(result) if m.role == "tool"]
        total = sum(self._tokens(result[i]) for i in tool_indices)
        # 从最旧开始压缩，保留最近 min_keep 条
        while tool_indices and len(tool_indices) > self.min_keep and total > self.max_tokens:
            index = tool_indices.pop(0)
            old = self._tokens(result[index])
            result[index] = _replace_content(result[index], "[工具结果已压缩]")
            total -= old
            total += self._tokens(result[index])

        if total > self.max_tokens:
            budget_chars = self.max_tokens * self.chars_per_token
            for index in tool_indices:
                text = result[index].content_text()
                if len(text) > budget_chars:
                    result[index] = _replace_content(
                        result[index],
                        text[:budget_chars] + "\n…（工具结果已压缩）",
                    )
        return result


@register_processor("tool_result_window")
class ToolResultWindowProcessor(ContextProcessor):
    """只保留最近 N 条工具结果。"""

    def __init__(self, keep_last: int = 3):
        super().__init__()
        self.keep_last = max(0, int(keep_last))

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        result = list(messages)
        tool_indices = [i for i, m in enumerate(result) if m.role == "tool"]
        if self.keep_last <= 0:
            drop = set(tool_indices)
        else:
            drop = set(tool_indices[:-self.keep_last])
        for index in drop:
            result[index] = _replace_content(result[index], "[较早的工具结果已省略]")
        return result


@register_processor("micro_compact")
class MicroCompactProcessor(ContextProcessor):
    """截断过长的消息。"""

    def __init__(self, max_chars: int = 2000):
        super().__init__()
        self.max_chars = max(1, int(max_chars))

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        result = []
        for message in messages:
            text = message.content_text()
            if len(text) > self.max_chars:
                message = _replace_content(
                    message,
                    text[:self.max_chars] + "\n…（内容已压缩）",
                )
            result.append(message)
        return result


@register_processor("message_offloader")
class MessageOffloader(ContextProcessor):
    """把较大的工具结果 offload 到文件，context 里保留头尾和提示。"""

    def __init__(
            self,
            directory: Optional[str] = None,
            threshold_chars: int = 2000,
            head_chars: int = 200,
            tail_chars: int = 200,
            keep_recent: int = 0,
    ):
        super().__init__()
        self.directory = Path(directory) if directory else Path(
            tempfile.mkdtemp(prefix="mokoko-offload-")
        )
        self.threshold_chars = max(0, int(threshold_chars))
        self.head_chars = max(0, int(head_chars))
        self.tail_chars = max(0, int(tail_chars))
        self.keep_recent = max(0, int(keep_recent))

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        result = list(messages)
        tool_indices = [i for i, m in enumerate(result) if m.role == "tool"]
        if self.keep_recent > 0:
            tool_indices = tool_indices[:-self.keep_recent]

        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        for number, index in enumerate(tool_indices):
            message = result[index]
            text = message.content_text()
            if len(text) < self.threshold_chars:
                continue
            path = self.directory / f"tool_result_{number}.txt"
            try:
                path.write_text(text, encoding="utf-8")
            except OSError:
                pass
            head = text[:self.head_chars]
            tail = text[-self.tail_chars:] if self.tail_chars else ""
            result[index] = _replace_content(
                message,
                f"{head}\n…（工具结果已 offload 到 {path}，共 {len(text)} 字符）…\n{tail}",
            )
        return result


@register_processor("message_summary_offloader")
class MessageSummaryOffloader(ContextProcessor):
    """把较早的对话轮次摘要后写入 system。"""

    name = "message_summary_offloader"

    def __init__(
            self,
            summarizer: Optional[Summarizer] = None,
            keep_recent_rounds: int = 2,
    ):
        super().__init__()
        self.summarizer = summarizer or default_summarizer
        self.keep_recent_rounds = max(0, int(keep_recent_rounds))

    def _summarize(self, messages: Sequence[BaseMessage]) -> str:
        try:
            return self.summarizer(messages)
        except Exception:
            return default_summarizer(messages)

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        systems = [m for m in messages if m.role == "system"]
        conversation = [m for m in messages if m.role != "system"]
        groups = _groups(conversation)
        if len(groups) <= self.keep_recent_rounds:
            return messages
        old = groups[:-self.keep_recent_rounds]
        kept = groups[-self.keep_recent_rounds:]
        summary = self._summarize(_flatten(old))
        return [*systems, SystemMessage(content=f"[之前的对话摘要] {summary}"),
                *_flatten(kept)]


@register_processor("dialogue_compressor")
class DialogueCompressor(MessageSummaryOffloader):
    name = "dialogue_compressor"


@register_processor("current_round_compressor")
class CurrentRoundCompressor(ContextProcessor):
    """当前轮只保留最近 N 条工具结果。"""

    def __init__(self, keep_tool_results: int = 1, summarizer: Optional[Summarizer] = None):
        super().__init__()
        self.keep_tool_results = max(0, int(keep_tool_results))
        self.summarizer = summarizer

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        groups = _groups([m for m in messages if m.role != "system"])
        if not groups:
            return messages
        current = groups[-1]
        tool_indices = [i for i, m in enumerate(current) if m.role == "tool"]
        if len(tool_indices) <= self.keep_tool_results:
            return messages
        drop = set(tool_indices[:-self.keep_tool_results])
        current = [
            _replace_content(m, "[较早的工具结果已省略]") if i in drop else m
            for i, m in enumerate(current)
        ]
        systems = [m for m in messages if m.role == "system"]
        groups[-1] = current
        return [*systems, *_flatten(groups)]


@register_processor("round_level_compressor")
class RoundLevelCompressor(MessageSummaryOffloader):
    name = "round_level_compressor"


@register_processor("full_compact")
class FullCompactProcessor(ContextProcessor):
    """把全部上下文压缩成一条摘要。"""

    def __init__(
            self,
            summarizer: Optional[Summarizer] = None,
            keep_recent_rounds: int = 0,
    ):
        super().__init__()
        self.summarizer = summarizer or default_summarizer
        self.keep_recent_rounds = max(0, int(keep_recent_rounds))

    def process(
            self,
            messages: List[BaseMessage],
            context: Optional[ContextProcessorContext] = None,
    ) -> List[BaseMessage]:
        systems = [m for m in messages if m.role == "system"]
        groups = _groups([m for m in messages if m.role != "system"])
        if not groups:
            return messages
        keep = groups[-self.keep_recent_rounds:] if self.keep_recent_rounds else []
        old = groups[:-self.keep_recent_rounds] if self.keep_recent_rounds else groups
        if not old:
            return messages
        try:
            summary = self.summarizer(_flatten(old))
        except Exception:
            summary = default_summarizer(_flatten(old))
        return [*systems, SystemMessage(content=f"[之前的对话摘要] {summary}"),
                *_flatten(keep)]


__all__ = [
    "ContextProcessorContext",
    "ContextProcessor",
    "Summarizer",
    "PROCESSOR_REGISTRY",
    "register_processor",
    "create_processor",
    "default_summarizer",
    "ToolResultBudgetProcessor",
    "ToolResultWindowProcessor",
    "MicroCompactProcessor",
    "MessageOffloader",
    "MessageSummaryOffloader",
    "DialogueCompressor",
    "CurrentRoundCompressor",
    "RoundLevelCompressor",
    "FullCompactProcessor",
]
