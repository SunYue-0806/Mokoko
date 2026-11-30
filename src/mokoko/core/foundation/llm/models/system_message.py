# -*- coding: UTF-8 -*-
"""system 消息。"""

from __future__ import annotations

from mokoko.core.foundation.llm.models.base_message import BaseMessage


class SystemMessage(BaseMessage):
    role: str = "system"


__all__ = ["SystemMessage"]
