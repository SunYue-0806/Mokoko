# -*- coding: UTF-8 -*-
"""fetch_webpage 工具：抓取网页并转成可读文本。"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, List, Optional

from mokoko.core.foundation.tool import Tool, ToolCard, ToolOutput
from mokoko.harness.tools.web.web_utils import (
    DEFAULT_MAX_CHARS,
    DEFAULT_TIMEOUT,
    MAX_RESPONSE_BYTES,
    MAX_TIMEOUT,
    WebError,
    WebUtils,
)


class FetchWebpageTool(Tool):
    """抓取 URL 的内容：HTML 转纯文本，纯文本/JSON 原样返回。"""

    def __init__(self, allowed_domains: Optional[List[str]] = None):
        super().__init__(
            ToolCard(
                name="fetch_webpage",
                description=(
                    "抓取网页并转成可读文本（HTML 会去掉脚本、样式，只保留正文）。"
                    "只支持 http/https；超时、二进制内容和过大的响应会返回失败。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "要抓取的 http/https URL"},
                        "timeout": {
                            "type": "integer",
                            "description": (
                                f"超时时间（秒），默认 {DEFAULT_TIMEOUT}，"
                                f"最大 {MAX_TIMEOUT}"
                            ),
                        },
                        "max_chars": {
                            "type": "integer",
                            "description": (
                                f"正文上限（字符），默认 {DEFAULT_MAX_CHARS}，"
                                "0 表示不限制"
                            ),
                        },
                    },
                    "required": ["url"],
                },
                # 只读网络请求，可以并发，也可以安全重试。
                parallel_safe=True,
                idempotent=True,
            )
        )
        self._web = WebUtils(allowed_domains)

    async def invoke(self, inputs: dict[str, Any], **kwargs) -> ToolOutput:
        try:
            url = WebUtils.validate_url(str(inputs.get("url") or ""))
            blocked = self._web.check_domain(url)
            if blocked:
                return self._failure(blocked)
        except WebError as exc:
            return self._failure(str(exc))

        timeout = WebUtils.resolve_timeout(inputs.get("timeout"))
        max_chars = WebUtils.resolve_max_chars(inputs.get("max_chars"))

        try:
            # urllib 是同步的，放进线程避免阻塞事件循环。
            result = await asyncio.to_thread(self._web.fetch, url, timeout)
        except WebError as exc:
            return self._failure(str(exc))
        except Exception as exc:
            return self._failure(f"抓取失败：{exc}")

        text = WebUtils.html_to_text(result.text) if result.is_html else result.text.strip()
        if not text:
            text = "（页面没有可提取的正文）"

        omitted = 0
        if max_chars > 0:
            text, omitted = WebUtils.truncate(text, max_chars)

        truncated = result.truncated or omitted > 0
        if truncated:
            text += "\n（内容已截断）"

        return ToolOutput(
            success=True,
            data={
                "content": text,
                "url": result.final_url,
                "status": result.status,
                "content_type": result.content_type,
                "truncated": truncated,
            },
        )

    async def stream(self, inputs: dict[str, Any], **kwargs) -> AsyncIterator[ToolOutput]:
        """当前一次返回完整结果。"""
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _failure(message: str) -> ToolOutput:
        return ToolOutput(success=False, error=message)


__all__ = ["FetchWebpageTool"]
