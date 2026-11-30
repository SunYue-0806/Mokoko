# -*- coding: UTF-8 -*-
"""按类别拆分的上下文用量。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class ContextUsageReport(BaseModel):
    """一次窗口构建的用量报告。"""

    total_tokens: int = 0
    system_tokens: int = 0
    history_tokens: int = 0
    context_tokens: int = 0
    tool_tokens: int = 0
    tool_result_tokens: int = 0
    message_count: int = 0
    context_window_tokens: Optional[int] = None

    @property
    def utilization(self) -> Optional[float]:
        if not self.context_window_tokens:
            return None
        return self.total_tokens / self.context_window_tokens


__all__ = ["ContextUsageReport"]
