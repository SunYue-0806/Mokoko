# -*- coding: UTF-8 -*-
"""兼容旧版位置参数写法的 ToolCall。"""

from __future__ import annotations

from typing import Any, Optional

from mokoko.core.foundation.llm.models.tool_call import ToolCall


class LLMToolCall(ToolCall):
    """``LLMToolCall(id, name, arguments)``。"""

    def __init__(
            self,
            id: Optional[str] = None,
            name: str = "",
            arguments: Any = "{}",
            **kwargs: Any,
    ):
        super().__init__(id=id, name=name, arguments=arguments, **kwargs)


__all__ = ["LLMToolCall"]
