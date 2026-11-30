# -*- coding: UTF-8 -*-
"""Agent 流式输出事件。"""

from __future__ import annotations

from typing import Any, Dict

from pydantic import BaseModel, Field


class AgentStreamEvent(BaseModel):
    """Agent 流式输出的一帧。"""

    type: str
    index: int = 0
    payload: Dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"type": self.type, "index": self.index, "payload": self.payload}


__all__ = ["AgentStreamEvent"]
