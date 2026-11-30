# -*- coding: UTF-8 -*-
"""兼容入口：工具定义已迁移到 ``tool/models``。"""

from mokoko.core.foundation.tool.models import (
    McpToolInfo,
    ToolInfo,
    ToolOutput,
    ToolTimeoutResult,
)

__all__ = ["ToolInfo", "ToolOutput", "ToolTimeoutResult", "McpToolInfo"]
