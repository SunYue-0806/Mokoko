# -*- coding: UTF-8 -*-
"""上下文引擎配置。

参考 agent-core ``ContextEngineConfig``，覆盖窗口、token、工具结果、
压缩、offload 和调试等主要开关。
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field


class ContextEngineConfig(BaseModel):
    """上下文引擎配置。"""

    # ---- 窗口 ----------------------------------------------------
    default_window_round_num: Optional[int] = Field(default=10, gt=0)
    default_window_message_num: Optional[int] = Field(default=None, gt=0)
    max_context_message_num: Optional[int] = Field(default=None, gt=0)
    max_tokens: Optional[int] = Field(default=None, gt=0)

    # ---- token ---------------------------------------------------
    tokenizer: Literal["char", "string", "tiktoken"] = Field(
        default="char",
        description="char=按字符数估算；string=按长度；tiktoken=需要安装 tiktoken",
    )
    chars_per_token: int = Field(default=4, gt=0)
    model_name: Optional[str] = Field(default=None)
    context_window_tokens: Optional[int] = Field(default=None, gt=0)

    # ---- 工具结果 ------------------------------------------------
    tool_result_max_chars: int = Field(default=4000, ge=0)
    tool_result_budget_tokens: Optional[int] = Field(default=None, gt=0)
    recent_tool_result_num: Optional[int] = Field(default=None, gt=0)

    # ---- 微压缩 / 摘要 ------------------------------------------
    micro_compact_max_chars: int = Field(default=0, ge=0)
    compression_strategy: Literal[
        "none", "truncate", "summarize", "drop_tool_results"
    ] = Field(default="none")
    compression_keep_recent_rounds: int = Field(default=2, ge=0)

    # ---- offload / reload ---------------------------------------
    enable_offload: bool = Field(default=False)
    offload_min_chars: int = Field(default=2000, ge=0)
    offload_dir: Optional[str] = Field(default=None)
    enable_reload: bool = Field(default=False)
    offload_keep_recent: int = Field(default=2, ge=0)

    # ---- 处理器 --------------------------------------------------
    processors: List[Tuple[str, Dict[str, Any]]] = Field(
        default_factory=list,
        description="额外的处理器链，格式 [(processor_name, config), ...]",
    )

    # ---- 调试 ----------------------------------------------------
    enable_context_debug: bool = Field(default=False)
    context_debug_dir: Optional[str] = Field(default=None)


__all__ = ["ContextEngineConfig"]
