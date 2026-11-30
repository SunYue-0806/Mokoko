# -*- coding: UTF-8 -*-
"""兼容入口：窗口定义已迁移到 ``context_engine/models``。"""

from mokoko.core.context_engine.models import (
    ContextStats,
    ContextWindow,
    ContextWindowChange,
)

__all__ = ["ContextStats", "ContextWindow", "ContextWindowChange"]
