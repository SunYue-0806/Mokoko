# -*- coding: UTF-8 -*-
"""文件工具的共同父类：统一卡片、异步外壳和失败结果。

拆出这个基类后，每个具体工具只需要写同步的 ``_run``，不必重复
``asyncio.to_thread``、异常兜底、``stream`` 这些固定套路。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator, Dict

from mokoko.core.foundation.tool import Tool, ToolCard, ToolOutput
from mokoko.harness.tools.file.file_utils import FileUtils, PathError


def failure(message: str) -> ToolOutput:
    """构造可被模型直接读懂的失败结果。"""
    return ToolOutput(success=False, error=message)


def build_file_card(
        name: str,
        description: str,
        parameters: Dict[str, Any],
        *,
        parallel_safe: bool = True,
        idempotent: bool = True,
) -> ToolCard:
    """只读文件工具的卡片：默认可并发、可重复执行。"""
    return ToolCard(
        name=name,
        description=description,
        input_params=parameters,
        parallel_safe=parallel_safe,
        idempotent=idempotent,
    )


class FileTool(Tool):
    """文件工具基类。

    子类只需要实现同步的 ``_run``；异步的 ``invoke`` / ``stream`` 以及
    异常兜底都由这里统一处理。
    """

    def __init__(
            self,
            card: ToolCard,
            base_dir: str | Path = ".",
            allow_outside: bool = False,
            read_tracker=None,
    ):
        super().__init__(card)
        self.utils = FileUtils(base_dir, allow_outside, read_tracker)

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        """同步执行工具逻辑，由子类实现。"""
        raise NotImplementedError

    async def invoke(self, inputs: Dict[str, Any], **kwargs) -> ToolOutput:
        """把同步 IO 放到线程里执行，避免阻塞事件循环。"""
        try:
            return await asyncio.to_thread(self._run, inputs or {})
        except PathError as exc:  # 用户输入错误，直接展示原因
            return failure(str(exc))
        except Exception as exc:  # 兜底：把意外异常也变成工具失败结果
            return failure(f"工具执行失败：{exc}")

    async def stream(self, inputs: Dict[str, Any], **kwargs) -> AsyncIterator[ToolOutput]:
        """这些工具都是一次性返回，流式接口直接复用 invoke。"""
        yield await self.invoke(inputs, **kwargs)


__all__ = ["FileTool", "build_file_card", "failure"]
