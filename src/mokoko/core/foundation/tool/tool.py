# -*- coding: UTF-8 -*-
"""工具的抽象基类与结果渲染。

``Tool`` = 元数据（ToolCard） + 执行能力（invoke / stream）。
所有具体工具（函数工具、MCP 工具、HTTP 工具……）都只需要继承它。
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, TypeVar

from mokoko.core.common.exception.codes import StatusCode
from mokoko.core.common.exception.errors import build_error
from mokoko.core.foundation.tool.models import ToolCard, ToolOutput

# 泛型参数：Input 是工具入参，Output 是工具返回值。
Input = TypeVar("Input", contravariant=True)
Output = TypeVar("Output", contravariant=True)

# 模型侧不能收到空结果，这两种情况各给一句占位文本。
EMPTY_SUCCESS_TEXT = "工具执行成功，但没有返回内容。"
EMPTY_FAILURE_TEXT = "工具执行失败，但没有提供错误信息。"


def _json_default(value: Any) -> Any:
    """把 JSON 无法直接序列化的对象转成可序列化形式。"""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return str(value)


def render_payload_text(data: Any) -> str:
    """把 ToolOutput.data 渲染成模型可读的文本。

    规则：
    1. 字符串原样返回；
    2. dict 且带 ``content`` 键时只渲染 content，其余键留给程序使用
       （例如同时携带图片等多模态数据）；
    3. 其他情况序列化成 JSON，保证至少"能读懂"。
    """
    if data is None:
        return ""
    if isinstance(data, dict) and "content" in data:
        data = data["content"]
        if data is None:
            return ""
    if isinstance(data, str):
        return data
    return json.dumps(data, ensure_ascii=False, default=_json_default)


def render_tool_output(output: ToolOutput) -> str:
    """ToolOutput 的默认渲染规则。

    成功渲染 data，失败渲染 error；两者都为空时给一句占位文本，
    避免模型收到空白结果。
    """
    if output.success:
        return render_payload_text(output.data) or EMPTY_SUCCESS_TEXT
    return output.error or render_payload_text(output.data) or EMPTY_FAILURE_TEXT


class Tool(ABC):
    """所有工具的抽象基类。"""

    def __init__(self, card: ToolCard):
        if card is None:
            raise build_error(StatusCode.TOOL_CARD_INVALID, card=card, reason="card 不能为 None")
        if not card.id:
            raise build_error(StatusCode.TOOL_CARD_INVALID, card=card, reason="card.id 不能为空")
        self._card = card

    @property
    def card(self) -> ToolCard:
        """工具元数据。"""
        return self._card

    def is_parallel_safe(self) -> bool:
        """是否允许与其他工具调用并发执行。"""
        return bool(getattr(self.card, "parallel_safe", True))

    def get_call_timeout(
            self,
            inputs: Dict[str, Any],
            *,
            default_timeout: float,
    ) -> float:
        """返回本次调用的外层超时预算（秒）。

        工具如果自带内部截止时间（例如命令行工具要留出杀进程、读输出的时间），
        可以覆写这个方法，返回"执行超时 + 清理宽限"。默认沿用传入的预算，
        即不改变运行时按卡片/全局配置算出的超时。
        """
        return default_timeout

    def render_for_llm(self, output: Any) -> str:
        """把 invoke 的返回值渲染成模型看到的纯文本。

        结构化结果本身会原样保留给日志/事件/护栏使用，只有这里返回的文本
        会进入工具结果消息。子类可以覆写它以自定义展示方式。
        """
        if not isinstance(output, ToolOutput):
            return str(output)
        return render_tool_output(output)

    @abstractmethod
    async def invoke(self, inputs: Input, **kwargs) -> Output:
        """一次性执行工具并返回完整结果。

        Args:
            inputs: 符合工具入参 schema 的结构化数据。
            **kwargs: 运行时传入的附加参数（超时、重试策略等）。
        """
        pass

    @abstractmethod
    async def stream(self, inputs: Input, **kwargs) -> AsyncIterator[Output]:
        """流式执行工具，逐个产出增量结果。

        Args:
            inputs: 符合工具入参 schema 的结构化数据。
            **kwargs: 运行时传入的附加参数。

        Yields:
            执行过程中的增量结果。
        """
        pass


__all__ = [
    "Input",
    "Output",
    "Tool",
    "ToolCard",
    "EMPTY_SUCCESS_TEXT",
    "EMPTY_FAILURE_TEXT",
    "render_payload_text",
    "render_tool_output",
]
