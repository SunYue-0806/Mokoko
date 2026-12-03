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
    stop_reason: str = "final"  # final / max_steps / model_error / interrupted
    error: Optional[str] = None
    session_id: Optional[str] = None
    session: Optional[Session] = field(default=None, repr=False, compare=False)
    # 只有 stop_reason == "interrupted" 时非空，记录被暂停的那一轮现场。
    interrupt: Optional[Any] = None
    # 一次运行的标识；resume 会沿用中断现场里的 run_id。
    run_id: str = ""
    # 本次运行（含恢复）的用量汇总。
    usage: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "steps": self.steps,
            "stop_reason": self.stop_reason,
            "error": self.error,
            "interrupt": self.interrupt.to_dict() if self.interrupt is not None else None,
            "run_id": self.run_id,
            "usage": self.usage.to_dict() if self.usage is not None else None,
            "session_id": self.session_id,
            "tool_results": [result.to_dict() for result in self.tool_results],
            "messages": [message.to_dict() for message in self.messages],
        }


__all__ = ["AgentResult"]
