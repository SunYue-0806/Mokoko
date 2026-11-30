# -*- coding: UTF-8 -*-
"""兼容旧代码的模型响应别名。"""

from __future__ import annotations

from mokoko.core.foundation.llm.models.assistant_message import AssistantMessage

ModelResponse = AssistantMessage

__all__ = ["ModelResponse"]
