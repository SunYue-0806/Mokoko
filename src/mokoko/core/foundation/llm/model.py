# -*- coding: UTF-8 -*-
"""模型抽象层。

``complete()`` 返回完整 ``AssistantMessage``，``stream()`` 返回增量
``AssistantMessageChunk``。具体厂商协议放在各自实现里。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, Optional, Sequence

from mokoko.core.foundation.llm.models import (
    AssistantMessage,
    AssistantMessageChunk,
    BaseMessage,
    ToolCallDelta,
)


class Model(ABC):
    """所有模型客户端的抽象基类。"""

    @abstractmethod
    async def complete(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> AssistantMessage:
        """根据消息历史生成下一条 assistant 回复。"""
        raise NotImplementedError

    async def stream(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> AsyncIterator[AssistantMessageChunk]:
        """默认流式实现：先完整调用，再切成增量 chunk。"""
        response = await self.complete(messages, tools=tools, **kwargs)
        text = response.content_text()
        for start in range(0, len(text), 8):
            yield AssistantMessageChunk(content=text[start:start + 8])
        if response.reasoning_content:
            yield AssistantMessageChunk(reasoning_content=response.reasoning_content)
        for index, call in enumerate(response.tool_calls or []):
            yield AssistantMessageChunk(tool_call_deltas=[ToolCallDelta(
                index=index,
                id=call.id,
                name=call.name,
                arguments=call.arguments,
            )])
        yield AssistantMessageChunk(
            finish_reason=response.finish_reason or "stop",
            usage_metadata=response.usage_metadata,
            response_id=response.response_id,
            response_model=response.response_model,
        )


__all__ = ["Model"]
