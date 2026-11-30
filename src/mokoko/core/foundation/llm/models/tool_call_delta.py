# -*- coding: UTF-8 -*-
"""tool_call 的流式分片。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class ToolCallDelta(BaseModel):
    """一次 tool_call 的流式分片。"""

    index: int = 0
    id: Optional[str] = None
    name: str = ""
    arguments: str = ""


__all__ = ["ToolCallDelta"]
