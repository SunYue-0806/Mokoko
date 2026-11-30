# -*- coding: UTF-8 -*-
"""工具超时结果。"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ToolTimeoutResult(BaseModel):
    """工具调用超时后的结果。"""

    success: bool = Field(default=False)
    data: Optional[Any] = Field(default=None)
    error: Optional[str] = Field(default=None)


__all__ = ["ToolTimeoutResult"]
