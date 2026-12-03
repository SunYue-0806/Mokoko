# -*- coding: UTF-8 -*-
"""Agent 流式事件类型常量。"""

from __future__ import annotations


class AgentStreamEventType:
    """流式事件类型常量。"""

    LLM_DELTA = "llm.delta"
    LLM_REASONING = "llm.reasoning"
    TOOL_START = "tool.start"
    TOOL_RESULT = "tool.result"
    INTERRUPT = "interrupt"
    FINAL = "final"
    ERROR = "error"


__all__ = ["AgentStreamEventType"]
