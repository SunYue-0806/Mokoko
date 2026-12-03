# -*- coding: UTF-8 -*-
"""工具执行中断信号：调用被暂停，等待人工确认。

为什么是异常，而不是一个失败的 ``ToolResult``：

- 失败结果会被当成「工具报错了」回给模型，模型会重试或换方案；
- 中断是**控制流**：整个 ReAct 循环必须停下来等人，不能让模型继续推理。

为什么继承 ``Exception`` 而不是 ``BaseException``：需要和普通异常一样
被正常捕获、被测试断言；代价是执行器里所有 ``except Exception`` 都必须
显式让路——``ToolExecutor._run_one`` 和 ``_execute_with_retry`` 已经处理。
"""

from __future__ import annotations

from typing import Iterable, List

from mokoko.core.foundation.tool.models.interrupt_request import InterruptRequest


class ToolInterrupt(Exception):
    """一次或多次工具调用被暂停。

    一轮里可能有多个工具需要确认，所以携带的是 ``requests`` 列表；
    恢复时按 ``tool_call_id`` 逐个对齐答案。
    """

    def __init__(self, requests: Iterable[InterruptRequest] = ()):
        self.requests: List[InterruptRequest] = list(requests)
        super().__init__(self._message())

    @property
    def tool_names(self) -> List[str]:
        return [request.tool_name for request in self.requests]

    @property
    def tool_call_ids(self) -> List[str]:
        return [request.tool_call_id for request in self.requests]

    def to_dict(self) -> dict:
        return {"requests": [request.to_dict() for request in self.requests]}

    def _message(self) -> str:
        names = ", ".join(self.tool_names) or "(未知工具)"
        return f"工具调用被暂停，等待人工确认：{names}"

    def __str__(self) -> str:
        # 异常被打印/记录时给出可读信息，而不是空字符串。
        return self._message()


__all__ = ["ToolInterrupt"]
