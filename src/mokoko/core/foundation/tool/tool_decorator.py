# -*- coding: UTF-8 -*-
"""``@tool`` 装饰器：把函数变成工具的最短路径。"""

from __future__ import annotations

from typing import Any, Callable, Optional, TypeVar, Union, overload

from mokoko.core.foundation.tool.function import LocalFunction
from mokoko.core.foundation.tool.models import ToolCard
from mokoko.core.foundation.tool.utils.schema_extractor import (
    build_input_model,
    extract_description,
)

F = TypeVar("F", bound=Callable[..., Any])


@overload
def tool(func: F) -> LocalFunction:
    ...


@overload
def tool(
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        card: Optional[ToolCard] = None,
) -> Callable[[F], LocalFunction]:
    ...


def tool(
        func: Optional[F] = None,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        card: Optional[ToolCard] = None,
) -> Union[LocalFunction, Callable[[F], LocalFunction]]:
    """把普通函数包装成工具。

    用法::

        @tool
        def add(a: int, b: int) -> int:
            \"\"\"两数相加。\"\"\"
            return a + b

        @tool(name="search", description="搜索网页")
        def search(query: str): ...

        @tool(card=ToolCard(name="write", parallel_safe=False))
        def write(path: str, content: str): ...
    """

    def decorator(fn: F) -> LocalFunction:
        tool_card = card
        if tool_card is None:
            try:
                input_params = build_input_model(fn)
            except Exception:
                input_params = {}
            tool_card = ToolCard(
                name=name or fn.__name__,
                description=description or extract_description(fn) or fn.__name__,
                input_params=input_params,
            )
        return LocalFunction(tool_card, fn)

    if func is None:
        return decorator
    return decorator(func)


__all__ = ["tool"]
