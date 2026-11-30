# -*- coding: UTF-8 -*-
"""用普通 Python 函数实现的工具（LocalFunction）。

这是整套工具系统里最常用的一种：只要写一个函数，就能变成一个工具。
"""

from __future__ import annotations

import inspect
from typing import Any, AsyncIterator, Callable, Dict, Optional, Type

from pydantic import BaseModel

from mokoko.core.common.exception.codes import StatusCode
from mokoko.core.common.exception.errors import build_error
from mokoko.core.foundation.tool.tool import Input, Output, Tool
from mokoko.core.foundation.tool.models import ToolCard
from mokoko.core.foundation.tool.utils.schema_extractor import build_input_model


class LocalFunction(Tool):
    """把函数包装成工具。
    Args:
        card: 工具元数据。
        func: 真正被执行的函数。
        render: 可选的渲染器，用来替换默认的 ``render_for_llm`` 行为。
    """

    def __init__(
            self,
            card: ToolCard,
            func: Callable,
            *,
            render: Optional[Callable[[Any], str]] = None,
    ):
        super().__init__(card)
        if func is None:
            raise build_error(
                StatusCode.TOOL_LOCAL_FUNCTION_FUNC_NOT_SUPPORTED,
                card=self._card,
                reason="func 不能为 None",
            )
        self._func = func
        self._render = render
        # 入参模型既负责校验，也负责补默认值；构造失败时降级为不校验。
        self._input_model = self._resolve_input_model(card)

    def _resolve_input_model(self, card: ToolCard) -> Optional[Type[BaseModel]]:
        """确定用哪个模型校验入参。"""
        # 优先级 1：调用方直接给了 Pydantic 模型。
        if inspect.isclass(card.input_params) and issubclass(card.input_params, BaseModel):
            return card.input_params
        # 优先级 2：从函数签名推导。若给了 JSON Schema 字典，它只用于描述模型，
        # 真正的校验仍以函数签名为准。
        try:
            return build_input_model(self._func)
        except Exception:
            return None

    def _validate(self, inputs: Input) -> Dict[str, Any]:
        """校验入参并补齐默认值。"""
        if isinstance(inputs, BaseModel):
            inputs = inputs.model_dump()
        if not isinstance(inputs, dict):
            inputs = dict(inputs or {})

        if self._input_model is None:
            return inputs
        try:
            return self._input_model(**inputs).model_dump()
        except Exception as exc:
            raise build_error(
                StatusCode.SCHEMA_VALIDATE_INVALID,
                reason=str(exc),
                data=inputs,
            ) from exc

    async def invoke(self, inputs: Input, **kwargs) -> Output:
        if inspect.isgeneratorfunction(self._func) or inspect.isasyncgenfunction(self._func):
            raise build_error(
                StatusCode.TOOL_LOCAL_FUNCTION_EXECUTION_ERROR,
                method="invoke",
                reason="函数是生成器，请使用 stream 调用",
                card=self._card,
            )

        data = self._validate(inputs)
        if inspect.iscoroutinefunction(self._func):
            return await self._func(**data)
        return self._func(**data)

    async def stream(self, inputs: Input, **kwargs) -> AsyncIterator[Output]:
        """流式执行生成器函数，逐个产出结果。"""
        data = self._validate(inputs)
        if inspect.isasyncgenfunction(self._func):
            async for item in self._func(**data):
                yield item
        elif inspect.isgeneratorfunction(self._func):
            for item in self._func(**data):
                yield item
        else:
            raise build_error(
                StatusCode.TOOL_LOCAL_FUNCTION_EXECUTION_ERROR,
                method="stream",
                reason="函数不是生成器，无法流式返回",
                card=self._card,
            )

    def render_for_llm(self, output: Any) -> str:
        """优先使用调用方传入的渲染器，否则走默认渲染规则。"""
        if self._render is None:
            return super().render_for_llm(output)
        return self._render(output)


__all__ = ["LocalFunction"]
