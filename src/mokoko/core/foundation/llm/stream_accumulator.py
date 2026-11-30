# -*- coding: UTF-8 -*-
"""把流式 chunk 合并成 AssistantMessage。"""

from __future__ import annotations

from typing import Dict, List, Optional

from mokoko.core.foundation.llm.models import AssistantMessageChunk
from mokoko.core.foundation.llm.models import AssistantMessage, ToolCall, UsageMetadata


class StreamAccumulator:
    """把 chunk 合并成 AssistantMessage。"""

    def __init__(self) -> None:
        self._content: List[str] = []
        self._reasoning: List[str] = []
        self._calls: Dict[int, Dict[str, str]] = {}
        self._finish_reason: Optional[str] = None
        self._usage: Optional[UsageMetadata] = None
        self._response_id: Optional[str] = None
        self._response_model: Optional[str] = None

    @property
    def content(self) -> str:
        return "".join(self._content)

    @property
    def reasoning_content(self) -> str:
        return "".join(self._reasoning)

    @property
    def finish_reason(self) -> Optional[str]:
        return self._finish_reason

    def add(self, chunk: AssistantMessageChunk) -> None:
        if chunk.content:
            self._content.append(chunk.content)
        if chunk.reasoning_content:
            self._reasoning.append(chunk.reasoning_content)
        for delta in chunk.tool_call_deltas:
            entry = self._calls.setdefault(
                int(delta.index), {"id": "", "name": "", "arguments": ""}
            )
            if delta.id:
                entry["id"] = delta.id
            if delta.name:
                entry["name"] = delta.name
            if delta.arguments:
                entry["arguments"] += delta.arguments
        if chunk.finish_reason is not None:
            self._finish_reason = chunk.finish_reason
        if chunk.usage_metadata is not None:
            self._usage = chunk.usage_metadata
        if chunk.response_id:
            self._response_id = chunk.response_id
        if chunk.response_model:
            self._response_model = chunk.response_model

    def message(self) -> AssistantMessage:
        tool_calls: List[ToolCall] = []
        for index in sorted(self._calls):
            entry = self._calls[index]
            if not entry["name"] and not entry["arguments"]:
                continue
            tool_calls.append(ToolCall(
                id=entry["id"] or f"call_{index}",
                name=entry["name"],
                arguments=entry["arguments"] or "{}",
                index=index,
            ))
        return AssistantMessage(
            content=self.content,
            tool_calls=tool_calls or None,
            finish_reason=self._finish_reason or "stop",
            reasoning_content=self.reasoning_content or None,
            usage_metadata=self._usage,
            response_id=self._response_id,
            response_model=self._response_model,
        )


__all__ = ["StreamAccumulator"]
