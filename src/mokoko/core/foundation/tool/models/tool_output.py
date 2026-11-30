# -*- coding: UTF-8 -*-
"""工具的标准结构化返回。"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ToolOutput(BaseModel):
    """工具 invoke 的标准返回。"""

    success: bool = Field(description="是否执行成功")
    data: Optional[Any] = Field(default=None, description="成功时的返回数据")
    error: Optional[str] = Field(default=None, description="失败时的错误信息")
    extracted_content: Optional[str] = Field(default=None, description="从结果中提取出的正文")
    include_extracted_content_only_once: bool = Field(
        default=False,
        description="提取出的正文是否只展示一次",
    )
    long_term_memory: Optional[str] = Field(default=None, description="需要写入长期记忆的内容")


__all__ = ["ToolOutput"]
