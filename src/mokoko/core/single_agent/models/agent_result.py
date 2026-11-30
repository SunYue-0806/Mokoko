# -*- coding: UTF-8 -*-
"""一次 ReAct 运行的结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from mokoko.core.foundation.llm import BaseMessage
from mokoko.core.foundation.tool import ToolResult
from mokoko.core.session import Session


@dataclass
class AgentResult:
    """一次 ReAct 运行的完整结果与轨迹。"""

    answer: str
    messages: List[BaseMessage] = field(default_factory=list)
    tool_results: List[ToolResult] = field(default_factory=list)
    steps: int = 0
    stop_reason: str = "final"  # final / max_steps / model_error
    error: Optional[str] = None
    session_id: Optional[str] = None
    session: Optional[Session] = field(default=None, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "steps": self.steps,
            "stop_reason": self.stop_reason,
            "error": self.error,
            "session_id": self.session_id,
            "tool_results": [result.to_dict() for result in self.tool_results],
            "messages": [message.to_dict() for message in self.messages],
        }


__all__ = ["AgentResult"]
