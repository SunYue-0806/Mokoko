# -*- coding: UTF-8 -*-
"""一次运行的用量汇总：token、调用次数、耗时。

为什么单独做一个对象，而不是从 `messages` 里现算：

- `messages` 是**历史**，可能被上下文裁剪、可能来自别的进程；
- 用量是**本次运行**的统计，必须和 `run_id`、步数绑定；
- 恢复（resume）跨进程后，历史里只有一部分消息，现算会漏。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Optional


@dataclass
class AgentUsage:
    """一次 ReAct 运行的累计用量。"""

    run_id: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    failed_tool_calls: int = 0
    steps: int = 0
    elapsed_seconds: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)

    def add_model_call(self, message: Any) -> "AgentUsage":
        """累加一次模型调用的用量；没有 usage_metadata 时只计次数。"""
        self.llm_calls += 1
        usage = getattr(message, "usage_metadata", None)
        if usage is None:
            return self
        prompt = int(getattr(usage, "input_tokens", 0) or 0)
        completion = int(getattr(usage, "output_tokens", 0) or 0)
        total = int(getattr(usage, "total_tokens", 0) or 0) or prompt + completion
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.total_tokens += total
        return self

    def add_tool_results(self, results: Iterable[Any]) -> "AgentUsage":
        for result in results:
            self.tool_calls += 1
            if not bool(getattr(result, "success", True)):
                self.failed_tool_calls += 1
        return self

    @property
    def tool_failure_rate(self) -> float:
        if not self.tool_calls:
            return 0.0
        return self.failed_tool_calls / self.tool_calls

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "llm_calls": self.llm_calls,
            "tool_calls": self.tool_calls,
            "failed_tool_calls": self.failed_tool_calls,
            "tool_failure_rate": round(self.tool_failure_rate, 4),
            "steps": self.steps,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
        }


__all__ = ["AgentUsage"]
