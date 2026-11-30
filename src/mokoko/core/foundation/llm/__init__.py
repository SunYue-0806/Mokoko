# -*- coding: UTF-8 -*-
"""LLM 抽象层：消息、模型接口和最小客户端。

当前提供：

- ``BaseMessage`` / ``SystemMessage`` / ``UserMessage`` / ``AssistantMessage``
  / ``ToolMessage``：类型化消息；
- ``ToolCall``：扁平工具调用，兼容 OpenAI 嵌套格式；
- ``UsageMetadata``：token 用量；
- ``AssistantMessageChunk`` / ``StreamAccumulator``：流式增量与合并；
- ``Model`` / ``ModelError``：模型抽象（complete + stream）；
- ``OpenAICompatibleModel``：OpenAI Chat Completions 兼容客户端；
- ``ScriptedModel``：按预设响应返回，用于测试和本地演示。

自定义厂商只需要继承 ``Model`` 并实现 ``complete()``。
"""

from mokoko.core.foundation.llm.model import Model
from mokoko.core.foundation.llm.model_error import ModelError
from mokoko.core.foundation.llm.scripted_model import ScriptedModel
from mokoko.core.foundation.llm.openai_compatible_model import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    OpenAICompatibleModel,
)
from mokoko.core.foundation.llm.models import (
    AssistantMessage,
    AssistantMessageChunk,
    BaseMessage,
    LLMToolCall,
    Message,
    ModelResponse,
    SystemMessage,
    ToolCall,
    ToolCallDelta,
    ToolMessage,
    UsageMetadata,
    UserMessage,
)
from mokoko.core.foundation.llm.stream_accumulator import StreamAccumulator

__all__ = [
    # 消息
    "BaseMessage",
    "SystemMessage",
    "UserMessage",
    "AssistantMessage",
    "ToolMessage",
    "Message",
    # 工具调用与用量
    "ToolCall",
    "LLMToolCall",
    "UsageMetadata",
    # 流式
    "AssistantMessageChunk",
    "ToolCallDelta",
    "StreamAccumulator",
    # 模型
    "Model",
    "ModelError",
    "OpenAICompatibleModel",
    "ScriptedModel",
    "ModelResponse",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
]
