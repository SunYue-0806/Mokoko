# -*- coding: UTF-8 -*-
"""一次窗口构建的统计信息。"""

from __future__ import annotations

from pydantic import BaseModel


class ContextStats(BaseModel):
    """一次窗口构建的统计信息。"""

    message_count: int = 0
    estimated_tokens: int = 0
    system_tokens: int = 0
    history_tokens: int = 0
    context_tokens: int = 0
    tool_tokens: int = 0
    tool_result_tokens: int = 0
    dropped_messages: int = 0
    truncated_tool_results: int = 0
    offloaded_messages: int = 0
    compressed_messages: int = 0


__all__ = ["ContextStats"]
