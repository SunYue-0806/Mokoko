# -*- coding: UTF-8 -*-
"""脚本化模型：按预设顺序返回响应，用于测试和本地演示。

它不访问网络，只负责把 ``AssistantMessage`` 一条条交出去；调用记录保存在
``calls`` 里，方便断言"第几次请求看到了什么消息/工具"。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from mokoko.core.foundation.llm.model import Model
from mokoko.core.foundation.llm.model_error import ModelError
from mokoko.core.foundation.llm.models import AssistantMessage, BaseMessage

ScriptedItem = Union[
    AssistantMessage,
    Callable[[Sequence[BaseMessage], Any], AssistantMessage],
]


class ScriptedModel(Model):
    """按顺序返回预设响应的模型。"""

    def __init__(self, responses: Sequence[ScriptedItem]):
        self.responses: List[ScriptedItem] = list(responses)
        self.calls: List[Dict[str, Any]] = []

    async def complete(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> AssistantMessage:
        self.calls.append({
            "messages": [message.to_dict() for message in messages],
            "tools": tools,
        })
        if not self.responses:
            raise ModelError("ScriptedModel 没有更多预设响应")

        item = self.responses.pop(0)
        if callable(item):
            return item(messages, tools)
        return item

    def add(self, response: ScriptedItem) -> None:
        self.responses.append(response)


__all__ = ["ScriptedModel"]
