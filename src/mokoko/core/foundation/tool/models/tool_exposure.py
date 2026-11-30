# -*- coding: UTF-8 -*-
"""工具对模型的曝光策略。"""

from __future__ import annotations

from enum import Enum


class ToolExposure(str, Enum):
    """控制工具何时出现在模型可见的工具列表里。"""

    DIRECT = "direct"
    DEFERRED = "deferred"


__all__ = ["ToolExposure"]
