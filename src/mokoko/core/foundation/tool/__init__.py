# -*- coding: UTF-8 -*-
"""工具系统：从"定义工具"到"交给模型"的最小闭环。

分层说明（按阅读顺序）：

1. ``models/``     工具定义：ToolCard / ToolInfo / ToolOutput / 枚举 / HookContext；
2. ``tool.py``     抽象出 Tool，规定 invoke / stream 两个入口；
3. ``tool_decorator.py``  ``@tool`` 装饰器，把函数变成工具；
4. ``function.py`` 用普通函数实现工具；
5. ``tool_registry.py`` 按名字登记与查找工具；
6. ``tool_executor.py`` 批量执行、并发/超时/重试；
7. ``utils/``      从函数签名自动提取 JSON Schema；
8. ``schema.py`` / ``exposure.py`` / ``execution.py`` 是旧路径兼容层。

最小用法::

    from mokoko.core.foundation.tool import tool, ToolRegistry

    @tool
    def add(a: int, b: int) -> int:
        \"\"\"两数相加。

        Args:
            a: 第一个加数。
            b: 第二个加数。
        \"\"\"
        return a + b

    registry = ToolRegistry()
    registry.register(add)
    await add.invoke({"a": 1, "b": 2})
"""

from mokoko.core.foundation.tool.tool import (
    EMPTY_FAILURE_TEXT,
    EMPTY_SUCCESS_TEXT,
    Input,
    Output,
    Tool,
    render_payload_text,
    render_tool_output,
)
from mokoko.core.foundation.tool.models import (
    InterruptRequest,
    McpToolInfo,
    ToolCall,
    ToolCard,
    ToolExecution,
    ToolExposure,
    ToolHookContext,
    ToolInfo,
    ToolOutput,
    ToolResult,
    ToolTimeoutResult,
)
from mokoko.core.foundation.tool.tool_executor import ToolExecutor
from mokoko.core.foundation.tool.function import LocalFunction
from mokoko.core.foundation.tool.tool_hook import ToolHook
from mokoko.core.foundation.tool.tool_interrupt import ToolInterrupt
from mokoko.core.foundation.tool.tool_auto_confirm import (
    AUTO_CONFIRM_KEY,
    forget_tools,
    is_tool_remembered,
    remember_tool,
)
from mokoko.core.foundation.tool.tool_grants import (
    TOOL_GRANT_KEY,
    consume_tool_grant,
    grant_tool_calls,
    pending_grants,
)
from mokoko.core.foundation.tool.tool_registry import ToolRegistry
from mokoko.core.foundation.tool.tool_decorator import tool

__all__ = [
    # 抽象基类与元数据
    "Tool",
    "ToolCard",
    "ToolInfo",
    "Input",
    "Output",
    # 运行时策略
    "ToolExposure",
    "ToolExecution",
    # 结果结构
    "ToolOutput",
    "ToolTimeoutResult",
    "McpToolInfo",
    "EMPTY_SUCCESS_TEXT",
    "EMPTY_FAILURE_TEXT",
    "render_payload_text",
    "render_tool_output",
    # 具体工具与创建方式
    "LocalFunction",
    "tool",
    "ToolRegistry",
    # 执行器 / Hook
    "ToolHook",
    "ToolHookContext",
    "ToolCall",
    "ToolResult",
    "ToolExecutor",
    # 中断（HITL）
    "ToolInterrupt",
    "InterruptRequest",
    # 恢复时的一次性通行证
    "TOOL_GRANT_KEY",
    "grant_tool_calls",
    "consume_tool_grant",
    "pending_grants",
    # 会话级"以后别再问"
    "AUTO_CONFIRM_KEY",
    "is_tool_remembered",
    "remember_tool",
    "forget_tools",
]
