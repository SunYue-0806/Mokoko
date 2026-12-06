# -*- coding: UTF-8 -*-
"""运行控制：让一次 ReAct 运行可以被"叫停"。

为什么不用 ``asyncio.Task.cancel()``：

- 取消会从任意 ``await`` 点抛 ``CancelledError``，可能正好落在
  "assistant 消息已追加、tool 结果还没写"的中间态；
- 被取消的协程拿不到返回值，调用方无法知道"停在哪一步、为什么停"；
- 测试里也很难断言一个"被打断的中间态"。

所以用**协作式取消**：外部只把标志位翻成 True，Agent 在安全点
（每一步开始前、执行工具前）主动检查并收尾——写出 ``cancelled`` 结果、
跑完 ``post_run()``，Session 仍然可用。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RunControl:
    """一次运行共享的取消开关。"""

    cancelled: bool = False
    cancel_reason: str = ""

    def cancel(self, reason: str = "用户取消") -> None:
        self.cancelled = True
        self.cancel_reason = reason or "用户取消"

    def reset(self) -> None:
        self.cancelled = False
        self.cancel_reason = ""


__all__ = ["RunControl"]
