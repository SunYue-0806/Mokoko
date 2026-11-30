# -*- coding: UTF-8 -*-
"""暴露给模型的工具描述。"""

from __future__ import annotations

import inspect
from typing import Any, Dict, Type, Union

from pydantic import BaseModel, Field

from mokoko.core.foundation.tool.utils.schema_extractor import schema_from_model


class ToolInfo(BaseModel):
    """与 OpenAI function calling 格式对齐的工具描述。"""

    type: str = Field(default="function")
    name: str = Field(default="")
    description: str = Field(default="")
    parameters: Union[Dict[str, Any], Type[BaseModel]] = Field(default_factory=dict)

    def to_openai_spec(self) -> Dict[str, Any]:
        parameters = self.parameters
        if inspect.isclass(parameters) and issubclass(parameters, BaseModel):
            parameters = schema_from_model(parameters)
        if not isinstance(parameters, dict) or not parameters:
            parameters = {"type": "object", "properties": {}}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description or "",
                "parameters": parameters,
            },
        }


__all__ = ["ToolInfo"]
