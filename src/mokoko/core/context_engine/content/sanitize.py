# -*- coding: UTF-8 -*-
"""内容清洗：去掉控制字符，避免异常内容进入模型请求。"""

from __future__ import annotations

import re
from typing import Any, List, Union

from mokoko.core.foundation.llm import BaseMessage

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(text: str) -> str:
    """去掉 NUL 和大部分控制字符，保留换行/制表。"""
    if not text:
        return text
    return _CONTROL_CHARS.sub("", text)


def sanitize_content(content: Union[str, List[Any]]) -> Union[str, List[Any]]:
    if isinstance(content, str):
        return sanitize_text(content)
    if isinstance(content, list):
        sanitized = []
        for item in content:
            if isinstance(item, str):
                sanitized.append(sanitize_text(item))
            elif isinstance(item, dict):
                sanitized.append({
                    key: sanitize_text(value) if isinstance(value, str) else value
                    for key, value in item.items()
                })
            else:
                sanitized.append(item)
        return sanitized
    return content


def sanitize_message(message: BaseMessage) -> BaseMessage:
    """返回清洗后的消息副本（不修改原消息）。"""
    content = sanitize_content(message.content)
    if content == message.content:
        return message
    return message.model_copy(update={"content": content})


__all__ = ["sanitize_text", "sanitize_content", "sanitize_message"]
