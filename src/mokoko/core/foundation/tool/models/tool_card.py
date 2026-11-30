# -*- coding: UTF-8 -*-
"""工具元数据。"""

from __future__ import annotations

import inspect
from typing import Any, Dict, Type

from pydantic import BaseModel, Field

from mokoko.core.common.schema.card import BaseCard
from mokoko.core.foundation.tool.models.tool_execution import ToolExecution
from mokoko.core.foundation.tool.models.tool_exposure import ToolExposure
from mokoko.core.foundation.tool.models.tool_info import ToolInfo
from mokoko.core.foundation.tool.utils.schema_extractor import schema_from_model


class ToolCard(BaseCard):
    """工具元数据。"""

    exposure: ToolExposure = Field(default=ToolExposure.DIRECT)
    execution: ToolExecution = Field(default=ToolExecution.SERVER)
    input_params: Dict[str, Any] | Type[BaseModel] = Field(default_factory=dict)
    parallel_safe: bool = Field(default=True)
    stateless: bool = Field(default=False)
    idempotent: bool = Field(default=False)
    properties: Dict[str, Any] = Field(default_factory=dict)

    def tool_info(self) -> ToolInfo:
        parameters = self.input_params
        if inspect.isclass(parameters) and issubclass(parameters, BaseModel):
            parameters = schema_from_model(parameters)
        return ToolInfo(
            name=self.name,
            description=self.description,
            parameters=parameters,
        )

    def to_openai_spec(self) -> Dict[str, Any]:
        return self.tool_info().to_openai_spec()


__all__ = ["ToolCard"]
