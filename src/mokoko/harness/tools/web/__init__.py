# -*- coding: UTF-8 -*-
"""web 工具包。

当前只有 ``fetch_webpage``：抓取网页并转成文本。后续的 ``web_search``
可以复用 ``WebUtils`` 的 URL 校验、抓取和截断能力。

    web/
    ├── web_utils.py              WebUtils：URL 校验、HTTP 抓取、HTML 转正文
    ├── fetch_webpage_tool.py     fetch_webpage
    └── （未来）web_search_tool.py
"""

from typing import List, Optional

from mokoko.core.foundation.tool import Tool
from mokoko.harness.tools.web.fetch_webpage_tool import FetchWebpageTool
from mokoko.harness.tools.web.web_utils import FetchResult, WebError, WebUtils


def create_web_tools(allowed_domains: Optional[List[str]] = None) -> List[Tool]:
    """一次性创建 web 工具，方便直接注册。"""
    return [FetchWebpageTool(allowed_domains)]


__all__ = [
    "FetchWebpageTool",
    "WebUtils",
    "WebError",
    "FetchResult",
    "create_web_tools",
]
