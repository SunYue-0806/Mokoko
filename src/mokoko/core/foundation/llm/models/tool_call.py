# -*- coding: UTF-8 -*-
"""模型发起的工具调用。"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from pydantic import BaseModel, model_validator


class ToolCall(BaseModel):
    """一次工具调用（扁平结构）。"""

    id: Optional[str] = None
    type: str = "function"
    name: str = ""
    arguments: str = "{}"
    index: Optional[int] = None
    response_item_id: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("arguments") is None:
            data["arguments"] = "{}"
        elif isinstance(data["arguments"], (dict, list)):
            data["arguments"] = json.dumps(data["arguments"], ensure_ascii=False)
        if data.get("id") is not None:
            data["id"] = str(data["id"])
        if not data.get("type"):
            data["type"] = "function"
        return data

    @classmethod
    def from_openai_dict(cls, data: Dict[str, Any]) -> "ToolCall":
        """兼容 OpenAI 嵌套格式 ``{"function": {"name", "arguments"}}``。"""
        function = data.get("function")
        function = function if isinstance(function, dict) else {}
        return cls(
            id=data.get("id"),
            type=data.get("type") or "function",
            name=function.get("name") or data.get("name") or "",
            arguments=function.get("arguments") or data.get("arguments") or "{}",
            index=data.get("index"),
            response_item_id=data.get("response_item_id"),
        )

    def to_openai_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "function": {
                "name": self.name,
                "arguments": self.arguments,
            },
        }
        if self.response_item_id is not None:
            data["response_item_id"] = self.response_item_id
        return data


__all__ = ["ToolCall"]
