# -*- coding: UTF-8 -*-
"""上下文窗口。"""

from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field

from mokoko.core.context_engine.models.context_stats import ContextStats
from mokoko.core.context_engine.models.context_usage_report import ContextUsageReport
from mokoko.core.foundation.llm import BaseMessage


class ContextWindow(BaseModel):
    """真正要发给模型的消息与工具快照。"""

    system_messages: List[BaseMessage] = Field(default_factory=list)
    context_messages: List[BaseMessage] = Field(default_factory=list)
    tools: List[Dict[str, Any]] = Field(default_factory=list)
    statistic: ContextStats = Field(default_factory=ContextStats)
    usage: ContextUsageReport = Field(default_factory=ContextUsageReport)

    def get_messages(self) -> List[BaseMessage]:
        return [*self.system_messages, *self.context_messages]

    def get_tools(self) -> List[Dict[str, Any]]:
        return self.tools


__all__ = ["ContextWindow"]
