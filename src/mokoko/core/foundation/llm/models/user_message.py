# -*- coding: UTF-8 -*-
"""user 消息。"""

from __future__ import annotations

from mokoko.core.foundation.llm.models.base_message import BaseMessage


class UserMessage(BaseMessage):
    role: str = "user"


__all__ = ["UserMessage"]
