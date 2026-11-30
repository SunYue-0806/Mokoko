# -*- coding: UTF-8 -*-
"""所有消息的公共字段。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field, model_validator

MESSAGE_ORIGIN_METADATA = "_mokoko_message_origin"
MESSAGE_SOURCE_KIND_METADATA = "_mokoko_message_source_kind"

MessageContent = Union[str, List[Union[str, Dict[str, Any]]]]


class BaseMessage(BaseModel):
    """所有消息的公共字段。"""

    role: str
    content: MessageContent = ""
    name: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _normalize_content(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("content") is None:
            data = dict(data)
            data["content"] = ""
        return data

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name is not None:
            data["name"] = self.name
        if self.metadata:
            data["metadata"] = self.metadata
        return data

    def to_openai_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name is not None:
            data["name"] = self.name
        return data

    def content_text(self) -> str:
        content = self.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text")
                    parts.append(text if isinstance(text, str) else str(item))
                else:
                    parts.append(str(item))
            return "\n".join(parts)
        return "" if content is None else str(content)

    def model_dump(self, **kwargs: Any) -> Dict[str, Any]:
        return self.to_dict()


__all__ = [
    "MESSAGE_ORIGIN_METADATA",
    "MESSAGE_SOURCE_KIND_METADATA",
    "MessageContent",
    "BaseMessage",
]
