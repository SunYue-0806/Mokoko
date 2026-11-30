# -*- coding: UTF-8 -*-
"""模型调用用量。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class UsageMetadata(BaseModel):
    """一次模型调用的用量信息。"""

    code: int = 0
    err_msg: str = ""
    model_name: str = ""
    task_id: str = ""
    prompt: str = ""
    first_token_time: str = ""
    request_start_time: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cache_tokens: int = 0
    cache_read_tokens: Optional[int] = None
    cache_miss_tokens: Optional[int] = None
    cache_write_tokens: Optional[int] = None
    cache_status: Optional[str] = None
    cache_source: Optional[str] = None
    cache_authoritative: bool = False
    cache_creation_input_tokens: Optional[int] = None
    reasoning_tokens: int = 0
    input_cost: float = 0.0
    output_cost: float = 0.0
    total_cost: float = 0.0
    total_latency: float = 0.0
    ttft_seconds: Optional[float] = None
    inter_token_latency_ms: Optional[float] = None
    reasoning_duration_ms: Optional[float] = None


__all__ = ["UsageMetadata"]
