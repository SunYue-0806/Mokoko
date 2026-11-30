# -*- coding: UTF-8 -*-
"""按 role 创建消息的兼容工厂。"""

from __future__ import annotations

from typing import Any

from mokoko.core.foundation.llm.models.assistant_message import AssistantMessage
from mokoko.core.foundation.llm.models.base_message import (
    BaseMessage,
    MessageContent,
)
from mokoko.core.foundation.llm.models.system_message import SystemMessage
from mokoko.core.foundation.llm.models.tool_message import ToolMessage
from mokoko.core.foundation.llm.models.user_message import UserMessage

_MESSAGE_TYPES = {
    "system": SystemMessage,
    "user": UserMessage,
    "assistant": AssistantMessage,
    "tool": ToolMessage,
}


def Message(role: str, content: MessageContent = "", **kwargs: Any) -> BaseMessage:
    """按 role 创建具体消息类型。"""
    cls = _MESSAGE_TYPES.get(role)
    if cls is None:
        return BaseMessage(role=role, content=content, **kwargs)
    return cls(content=content, **kwargs)


__all__ = ["Message"]
