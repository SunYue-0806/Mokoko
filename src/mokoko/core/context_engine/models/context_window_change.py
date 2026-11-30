# -*- coding: UTF-8 -*-
"""两次模型窗口之间的变化。"""

from __future__ import annotations

from pydantic import BaseModel


class ContextWindowChange(BaseModel):
    """两次模型窗口之间的变化。"""

    changed: bool = False
    previous_message_count: int = 0
    new_message_count: int = 0
    added_messages: int = 0
    removed_messages: int = 0
    common_prefix: int = 0


__all__ = ["ContextWindowChange"]
