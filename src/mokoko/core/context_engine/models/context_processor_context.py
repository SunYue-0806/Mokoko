# -*- coding: UTF-8 -*-
"""处理器运行时上下文。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field

from mokoko.core.context_engine.config import ContextEngineConfig


class ContextProcessorContext(BaseModel):
    """处理器运行时上下文。"""

    config: ContextEngineConfig = Field(default_factory=ContextEngineConfig)
    context_id: Optional[str] = None
    session_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


__all__ = ["ContextProcessorContext"]
