# -*- coding: UTF-8 -*-
"""上下文压缩策略。"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from mokoko.core.context_engine.processor import default_summarizer
from mokoko.core.foundation.llm import BaseMessage, SystemMessage

Summarizer = Callable[[Sequence[BaseMessage]], str]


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


def _summarize(messages: Sequence[BaseMessage], summarizer: Optional[Summarizer]) -> str:
    if summarizer is None:
        return default_summarizer(messages)
    try:
        return summarizer(messages)
    except Exception:
        return default_summarizer(messages)


def compress_messages(
        messages: Sequence[BaseMessage],
        strategy: str,
        keep_recent_rounds: int,
        summarizer: Optional[Summarizer] = None,
) -> tuple[List[BaseMessage], bool]:
    """按策略压缩消息；返回 (新消息, 是否变化)。"""
    source = list(messages)
    if strategy == "none" or not source:
        return source, False

    systems = [m for m in source if m.role == "system"]
    conversation = [m for m in source if m.role != "system"]
    groups = _groups(conversation)
    if not groups:
        return source, False

    keep = max(0, int(keep_recent_rounds))

    if strategy == "truncate":
        if len(groups) <= keep:
            return source, False
        kept = groups[-keep:] if keep else []
        return systems + _flatten(kept), True

    if strategy == "summarize":
        if len(groups) <= keep:
            return source, False
        old = groups[:-keep] if keep else groups
        summary = _summarize(_flatten(old), summarizer)
        kept = groups[-keep:] if keep else []
        return (
            systems + [SystemMessage(content=f"[之前的对话摘要] {summary}")] + _flatten(kept),
            True,
        )

    if strategy == "drop_tool_results":
        threshold = len(groups) - keep if keep else len(groups)
        changed = False
        result: List[BaseMessage] = []
        for index, group in enumerate(groups):
            for message in group:
                if index < threshold and message.role == "tool":
                    result.append(message.model_copy(update={"content": "[工具结果已省略]"}))
                    changed = True
                else:
                    result.append(message)
        return (systems + result, changed) if changed else (source, False)

    return source, False


def build_compressed_messages(
        messages: Sequence[BaseMessage],
        keep_recent_rounds: int,
        max_tool_chars: int = 600,
) -> List[BaseMessage]:
    """构建用于模型溢出重试的激进压缩消息。"""
    systems = [m for m in messages if m.role == "system"]
    conversation = [m for m in messages if m.role != "system"]
    groups = _groups(conversation)
    keep = max(1, int(keep_recent_rounds))
    kept = groups[-keep:] if groups else []
    compressed: List[BaseMessage] = [*systems]
    for message in _flatten(kept):
        if message.role == "tool":
            text = message.content_text()
            if len(text) > max_tool_chars:
                note = "\n…（上下文溢出，工具结果已压缩）"
                message = message.model_copy(update={
                    "content": text[:max(0, max_tool_chars - len(note))] + note,
                })
        compressed.append(message)
    return compressed


__all__ = ["compress_messages", "build_compressed_messages"]
