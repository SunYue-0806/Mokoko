# -*- coding: UTF-8 -*-
"""兼容入口：消息定义已迁移到 ``llm/models``。"""

from mokoko.core.foundation.llm.models import (
    MESSAGE_ORIGIN_METADATA,
    MESSAGE_SOURCE_KIND_METADATA,
    AssistantMessage,
    BaseMessage,
    LLMToolCall,
    Message,
    MessageContent,
    ModelResponse,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UsageMetadata,
    UserMessage,
)

__all__ = [
    "MESSAGE_ORIGIN_METADATA",
    "MESSAGE_SOURCE_KIND_METADATA",
    "MessageContent",
    "UsageMetadata",
    "ToolCall",
    "BaseMessage",
    "SystemMessage",
    "UserMessage",
    "AssistantMessage",
    "ToolMessage",
    "Message",
    "ModelResponse",
    "LLMToolCall",
]
