# -*- coding: UTF-8 -*-
"""工具执行方式。"""

from __future__ import annotations

from enum import Enum


class ToolExecution(str, Enum):
    """一次工具调用由谁来真正执行。"""

    SERVER = "server"
    CLIENT = "client"


__all__ = ["ToolExecution"]
