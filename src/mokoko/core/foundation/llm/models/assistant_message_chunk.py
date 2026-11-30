# -*- coding: UTF-8 -*-
"""assistant 回复的流式增量。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from mokoko.core.foundation.llm.models.usage_metadata import UsageMetadata
from mokoko.core.foundation.llm.models.tool_call_delta import ToolCallDelta


class AssistantMessageChunk(BaseModel):
    """assistant 回复的增量分片。"""

    content: str = ""
    reasoning_content: str = ""
    tool_call_deltas: List[ToolCallDelta] = Field(default_factory=list)
    finish_reason: Optional[str] = None
    usage_metadata: Optional[UsageMetadata] = None
    response_id: Optional[str] = None
    response_model: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None

    def has_output(self) -> bool:
        return bool(self.content or self.reasoning_content or self.tool_call_deltas)


__all__ = ["AssistantMessageChunk"]
