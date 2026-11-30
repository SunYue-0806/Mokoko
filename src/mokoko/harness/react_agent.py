# -*- coding: UTF-8 -*-
"""兼容入口：ReActAgent 已移动到核心层。

新代码建议从 ``mokoko.core.single_agent`` 或 ``mokoko.harness`` 导入。
"""

from mokoko.core.single_agent.react_agent import (
    DEFAULT_MAX_STEPS,
    DEFAULT_SYSTEM_PROMPT,
    ReActAgent,
    AgentResult,
)
from mokoko.core.single_agent.models import AgentStreamEvent, AgentStreamEventType

__all__ = ["ReActAgent", "AgentResult", "DEFAULT_SYSTEM_PROMPT", "DEFAULT_MAX_STEPS"]
