# -*- coding: UTF-8 -*-
"""模型 context overflow 识别。"""

from __future__ import annotations

from typing import Any, List, Optional, Set

_CONTEXT_OVERFLOW_PHRASES = (
    "context length",
    "context window",
    "maximum context",
    "context limit",
    "prompt is too long",
    "prompt too long",
    "input is too long",
    "input too long",
    "range of input length",
)


def is_context_overflow_error(exception: Optional[Exception]) -> bool:
    """判断异常是否描述输入上下文超限。"""
    if exception is None:
        return False
    for text in iter_exception_texts(exception):
        message = text.casefold().replace("_", " ").replace("-", " ")
        if any(phrase in message for phrase in _CONTEXT_OVERFLOW_PHRASES):
            return True
        if "token limit" in message and not any(
                term in message for term in ("output", "completion", "response")
        ):
            return True
    return False


def iter_exception_texts(
        value: Any,
        depth: int = 0,
        seen: Optional[Set[int]] = None,
) -> List[str]:
    """收集异常本身、包装字段和 cause 链中的文本。"""
    seen = seen or set()
    if value is None or depth > 5 or id(value) in seen:
        return []
    seen.add(id(value))
    texts = [str(value)]
    if isinstance(value, dict):
        texts.extend(str(item) for item in value.values())
    for attr in ("message", "body", "details", "error", "errors", "reason",
                 "cause", "__cause__", "__context__"):
        try:
            nested = getattr(value, attr, None)
        except Exception:
            nested = None
        if nested is not None and nested is not value:
            texts.extend(iter_exception_texts(nested, depth + 1, seen))
    return texts


__all__ = ["is_context_overflow_error", "iter_exception_texts"]
