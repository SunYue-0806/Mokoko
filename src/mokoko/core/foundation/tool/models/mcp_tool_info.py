# -*- coding: UTF-8 -*-
"""MCP 工具描述。"""

from __future__ import annotations

from pydantic import Field

from mokoko.core.foundation.tool.models.tool_info import ToolInfo


class McpToolInfo(ToolInfo):
    """比普通工具多一个 MCP 服务名。"""

    server_name: str = Field(description="该工具所属的 MCP 服务名")


__all__ = ["McpToolInfo"]
