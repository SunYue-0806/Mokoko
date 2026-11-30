# -*- coding: UTF-8 -*-
"""token 计数。

内置：

- ``StringLengthCounter``：按字符长度；
- ``CharTokenCounter``：按字符数 / chars_per_token 估算；
- ``TiktokenCounter``：可选，安装了 ``tiktoken`` 才能用。

``select_token_counter(config)`` 根据配置选择计数器，选不到时回退到字符估算。
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, Protocol, Sequence

from mokoko.core.context_engine.config import ContextEngineConfig
from mokoko.core.foundation.llm import BaseMessage


class TokenCounter(Protocol):
    """token 计数器接口。"""

    def count_text(self, text: str) -> int:
        ...


class StringLengthCounter:
    """按字符长度计数（最保守的下界估算）。"""

    def count_text(self, text: str) -> int:
        return len(text or "")


class CharTokenCounter:
    """按字符数估算 token：默认 4 个字符约等于 1 个 token。"""

    def __init__(self, chars_per_token: int = 4):
        self.chars_per_token = max(1, int(chars_per_token))

    def count_text(self, text: str) -> int:
        if not text:
            return 0
        ascii_chars = sum(1 for char in text if ord(char) < 128)
        non_ascii_chars = len(text) - ascii_chars
        ascii_tokens = (ascii_chars + self.chars_per_token - 1) // self.chars_per_token
        return max(1, ascii_tokens + non_ascii_chars)


class TiktokenCounter:
    """基于 tiktoken 的精确计数；需要额外安装 tiktoken。"""

    def __init__(self, model: str = "gpt-4o-mini", encoding_name: Optional[str] = None):
        try:
            import tiktoken  # type: ignore
        except ImportError as exc:
            raise ImportError(
                "TiktokenCounter 需要安装 tiktoken：uv add tiktoken"
            ) from exc
        self._encoding = (
            tiktoken.get_encoding(encoding_name)
            if encoding_name
            else tiktoken.encoding_for_model(model)
        )

    def count_text(self, text: str) -> int:
        if not text:
            return 0
        return len(self._encoding.encode(text))


def count_message(counter: TokenCounter, message: BaseMessage) -> int:
    """估算一条消息的 token（含结构开销）。"""
    parts = [message.content_text()]
    for call in getattr(message, "tool_calls", None) or []:
        parts.append(call.name)
        parts.append(call.arguments)
    tool_call_id = getattr(message, "tool_call_id", None)
    if tool_call_id:
        parts.append(tool_call_id)
    return 4 + counter.count_text("\n".join(parts))


def count_tools(
        counter: TokenCounter,
        tools: Optional[Sequence[Dict[str, Any]]],
) -> int:
    if not tools:
        return 0
    return counter.count_text(json.dumps(list(tools), ensure_ascii=False))


def select_token_counter(config: ContextEngineConfig) -> TokenCounter:
    """按配置选择 token 计数器；失败时回退到字符估算。"""
    if config.tokenizer == "string":
        return StringLengthCounter()
    if config.tokenizer == "tiktoken":
        try:
            return TiktokenCounter(model=config.model_name or "gpt-4o-mini")
        except Exception:
            pass
    return CharTokenCounter(config.chars_per_token)


# 兼容旧测试/调用
def count_message_tokens(counter: TokenCounter, message: BaseMessage) -> int:
    return count_message(counter, message)


__all__ = [
    "TokenCounter",
    "StringLengthCounter",
    "CharTokenCounter",
    "TiktokenCounter",
    "select_token_counter",
    "count_message",
    "count_tools",
    "count_message_tokens",
]
