# -*- coding: UTF-8 -*-
"""tool 消息。"""

from __future__ import annotations

from typing import Any, Dict

from mokoko.core.foundation.llm.models.base_message import BaseMessage


class ToolMessage(BaseMessage):
    role: str = "tool"
    tool_call_id: str

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["tool_call_id"] = self.tool_call_id
        return data

    def to_openai_dict(self) -> Dict[str, Any]:
        data = super().to_openai_dict()
        data["tool_call_id"] = self.tool_call_id
        return data


__all__ = ["ToolMessage"]
