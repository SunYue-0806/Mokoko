# -*- coding: UTF-8 -*-
"""assistant 消息。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import Field, model_validator

from mokoko.core.foundation.llm.models.base_message import BaseMessage
from mokoko.core.foundation.llm.models.tool_call import ToolCall
from mokoko.core.foundation.llm.models.usage_metadata import UsageMetadata


class AssistantMessage(BaseMessage):
    role: str = "assistant"
    tool_calls: Optional[List[ToolCall]] = None
    finish_reason: str = "null"
    reasoning_content: Optional[str] = None
    parser_content: Optional[Any] = None
    usage_metadata: Optional[UsageMetadata] = None
    prompt_token_ids: Optional[List[int]] = None
    completion_token_ids: Optional[List[int]] = None
    logprobs: Optional[Any] = None
    response_id: Optional[str] = None
    response_model: Optional[str] = None
    provider_metadata: Dict[str, Any] = Field(default_factory=dict)
    provider_content: Optional[Any] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_tool_calls(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("content") is None:
            data["content"] = ""
        if data.get("finish_reason") is None:
            data["finish_reason"] = "null"

        calls = data.get("tool_calls")
        if calls:
            converted: List[Any] = []
            for item in calls:
                if isinstance(item, ToolCall):
                    converted.append(item)
                elif isinstance(item, dict):
                    if isinstance(item.get("function"), dict):
                        converted.append(ToolCall.from_openai_dict(item))
                    else:
                        converted.append(ToolCall(**item))
            data["tool_calls"] = converted
        return data

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        if self.tool_calls:
            data["tool_calls"] = [call.to_openai_dict() for call in self.tool_calls]
        if self.finish_reason is not None:
            data["finish_reason"] = self.finish_reason
        if self.reasoning_content is not None:
            data["reasoning_content"] = self.reasoning_content
        if self.parser_content is not None:
            data["parser_content"] = self.parser_content
        if self.usage_metadata is not None:
            data["usage_metadata"] = self.usage_metadata.model_dump()
        if self.prompt_token_ids is not None:
            data["prompt_token_ids"] = self.prompt_token_ids
        if self.completion_token_ids is not None:
            data["completion_token_ids"] = self.completion_token_ids
        if self.logprobs is not None:
            data["logprobs"] = self.logprobs
        if self.response_id is not None:
            data["response_id"] = self.response_id
        if self.response_model is not None:
            data["response_model"] = self.response_model
        return data

    def to_openai_dict(self) -> Dict[str, Any]:
        data = super().to_openai_dict()
        if self.tool_calls:
            data["tool_calls"] = [call.to_openai_dict() for call in self.tool_calls]
        return data


__all__ = ["AssistantMessage"]
