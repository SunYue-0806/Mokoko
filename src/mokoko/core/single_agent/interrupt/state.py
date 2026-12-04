# -*- coding: UTF-8 -*-
"""中断现场：被暂停的那一轮，恢复时需要知道的一切。

只存**恢复必需**的数据，不存派生数据：

- ``ai_message.tool_calls`` 就是待执行的调用，不再单独存一份 pending calls；
- 中断时工具一个都没执行，所以也没有"已完成的结果"要存。

状态以 dict 形式放进 ``session.state[INTERRUPTION_KEY]``，这样 Session 的
快照（checkpointer）天然带上它，不需要改 Checkpointer 接口。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from mokoko.core.foundation.llm import AssistantMessage, Message
from mokoko.core.foundation.tool.models import InterruptRequest

from mokoko.core.single_agent.interrupt.models import InterruptAnswer

# Session.state 里的内部键；双下划线前缀用于和用户自己的 state 区分。
INTERRUPTION_KEY = "__react_agent_interruption__"


@dataclass
class InterruptionState:
    """一次被暂停的 ReAct 迭代。"""

    ai_message: AssistantMessage
    requests: List[InterruptRequest]
    iteration: int
    original_query: str = ""
    answers: List[InterruptAnswer] = field(default_factory=list)
    # 沿用同一个 run_id，恢复后的 trace 才能和中断前拼在一起。
    run_id: str = ""

    @property
    def pending_tool_calls(self) -> List[Any]:
        """等待执行的工具调用；直接来自那条 assistant 消息。"""
        return list(self.ai_message.tool_calls or [])

    @property
    def pending_tool_call_ids(self) -> List[str]:
        return [str(call.id or "") for call in self.pending_tool_calls]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ai_message": self.ai_message.to_dict(),
            "requests": [request.to_dict() for request in self.requests],
            "iteration": int(self.iteration),
            "original_query": self.original_query,
            "answers": [answer.to_dict() for answer in self.answers],
            "run_id": self.run_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "InterruptionState":
        raw_message = dict(data.get("ai_message") or {})
        raw_message.setdefault("role", "assistant")
        raw_message.setdefault("content", "")
        message = Message(**raw_message)
        if not isinstance(message, AssistantMessage):
            # 防止脏数据把工具调用丢掉：类型不对就重建。
            message = AssistantMessage(**raw_message)

        return cls(
            ai_message=message,
            requests=[
                InterruptRequest(
                    tool_call_id=str(item.get("tool_call_id") or ""),
                    tool_name=str(item.get("tool_name") or ""),
                    arguments=dict(item.get("arguments") or {}),
                    reason=str(item.get("reason") or ""),
                )
                for item in data.get("requests") or []
            ],
            iteration=int(data.get("iteration") or 0),
            original_query=str(data.get("original_query") or ""),
            answers=[
                InterruptAnswer.from_dict(item)
                for item in data.get("answers") or []
            ],
            run_id=str(data.get("run_id") or ""),
        )


__all__ = ["INTERRUPTION_KEY", "InterruptionState"]
