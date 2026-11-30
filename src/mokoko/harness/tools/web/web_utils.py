# -*- coding: UTF-8 -*-
"""web 工具的公共能力：URL 校验、HTTP 抓取、HTML 转正文。

为了保持"零依赖"，这里只用标准库：

- ``urllib.request`` 发请求（自动跟随重定向）；
- ``html.parser`` 把 HTML 转成可读文本；
- 抓取是同步的，由工具层放进 ``asyncio.to_thread`` 执行。

真正的浏览器级需求（JS 渲染、代理池、HTTP/2）不在这一层的范围内。
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

# 单次响应的字节上限，防止一个文件把内存和上下文打爆。
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT = 30
MAX_TIMEOUT = 120
DEFAULT_MAX_CHARS = 20000

DEFAULT_USER_AGENT = "MokokoBot/0.1 (+https://github.com/mokoko)"


class WebError(ValueError):
    """URL 或抓取过程不合法，属于用户输入/网络错误。"""


@dataclass(frozen=True)
class FetchResult:
    """一次抓取的结构化结果。"""

    url: str
    final_url: str
    status: int
    content_type: str
    charset: str
    text: str
    is_html: bool
    truncated: bool


# 这些标签里的内容不是正文，直接跳过。
_SKIP_TAGS = frozenset({
    "script", "style", "noscript", "template", "svg", "canvas", "iframe",
})
# 这些标签在文本里换行，保证段落、列表、表格不会粘成一行。
_BLOCK_TAGS = frozenset({
    "p", "div", "br", "hr", "li", "ul", "ol", "dl", "dt", "dd",
    "tr", "td", "th", "table", "section", "article", "header", "footer",
    "main", "aside", "nav", "blockquote", "pre", "figure", "figcaption",
    "h1", "h2", "h3", "h4", "h5", "h6",
})
# 明确不支持直接读取的二进制类型。
_BINARY_PREFIXES = ("image/", "audio/", "video/")
_BINARY_TYPES = frozenset({
    "application/pdf", "application/zip", "application/octet-stream",
    "application/x-gzip", "application/x-tar",
})


class _HtmlTextExtractor(HTMLParser):
    """把 HTML 拆成纯文本：跳过脚本样式，块级标签换行。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag.lower() in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


class WebUtils:
    """web 工具的公共配置与函数。"""

    MAX_RESPONSE_BYTES = MAX_RESPONSE_BYTES
    DEFAULT_TIMEOUT = DEFAULT_TIMEOUT
    MAX_TIMEOUT = MAX_TIMEOUT
    DEFAULT_MAX_CHARS = DEFAULT_MAX_CHARS

    def __init__(self, allowed_domains: Optional[List[str]] = None):
        # 为空表示不限制域名；设置后只允许这些域名及其子域名。
        self.allowed_domains = [item.lower().strip() for item in (allowed_domains or []) if item]

    @staticmethod
    def validate_url(raw: str) -> str:
        """校验并返回 URL；只接受 http / https。"""
        url = (raw or "").strip()
        if not url:
            raise WebError("缺少 url")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise WebError("只支持 http/https URL")
        if not parsed.netloc:
            raise WebError("URL 缺少主机名")
        return url

    def check_domain(self, url: str) -> Optional[str]:
        """命中域名黑名单时返回拒绝原因，否则返回 None。"""
        if not self.allowed_domains:
            return None
        host = (urlparse(url).hostname or "").lower()
        for allowed in self.allowed_domains:
            if host == allowed or host.endswith("." + allowed):
                return None
        return f"域名 {host} 不在允许列表中"

    @classmethod
    def resolve_timeout(cls, raw: object) -> int:
        """把 timeout 夹取到 [1, MAX_TIMEOUT]。"""
        if raw in (None, ""):
            value = cls.DEFAULT_TIMEOUT
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = cls.DEFAULT_TIMEOUT
        return max(1, min(value, cls.MAX_TIMEOUT))

    @classmethod
    def resolve_max_chars(cls, raw: object) -> int:
        """把 max_chars 归一化；0 表示不限制，其余最小 200。"""
        if raw in (None, ""):
            value = cls.DEFAULT_MAX_CHARS
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = cls.DEFAULT_MAX_CHARS
        if value == 0:
            return 0
        return max(200, value)

    @staticmethod
    def truncate(text: str, limit: int) -> Tuple[str, int]:
        """保留头尾、省略中间，返回 (截断后的文本, 省略的字符数)。"""
        if limit <= 0 or len(text) <= limit:
            return text, 0
        head = limit * 2 // 3
        tail = limit - head
        omitted = len(text) - head - tail
        text = (
            f"{text[:head]}\n"
            f"…（省略 {omitted} 个字符，可用 max_chars 调整上限）…\n"
            f"{text[-tail:]}"
        )
        return text, omitted

    @staticmethod
    def html_to_text(html: str) -> str:
        """把 HTML 转成按块分行的纯文本。"""
        parser = _HtmlTextExtractor()
        try:
            parser.feed(html)
            parser.close()
        except Exception:
            # 极端畸形 HTML 不让整次抓取失败，退化为正则去标签。
            return _fallback_strip_tags(html)

        lines = []
        for line in parser.text().splitlines():
            # 压缩连续空白，去掉零宽/不换行空格。
            line = re.sub(r"[ \t\u00a0]+", " ", line).strip()
            if line:
                lines.append(line)
        return "\n".join(lines)

    def fetch(
            self,
            url: str,
            timeout: int,
            max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> FetchResult:
        """同步抓取 URL 并返回结构化结果。调用方负责放进线程执行。"""
        request = Request(
            url,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
                "Accept-Encoding": "identity",
            },
        )

        try:
            with urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                final_url = response.geturl()
                content_type = response.headers.get("Content-Type", "") or ""
                encoding = response.headers.get("Content-Encoding", "").lower()
                raw = response.read(max_bytes + 1)
        except HTTPError as exc:
            raise WebError(f"HTTP {exc.code}：{exc.reason}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                raise WebError(f"请求超时（{timeout} 秒）") from exc
            raise WebError(f"请求失败：{reason}") from exc

        truncated = len(raw) > max_bytes
        raw = raw[:max_bytes]
        if encoding == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                # 截断过的 gzip 无法解压，保留原始字节让下面的解码兜底。
                pass

        mime = content_type.split(";")[0].strip().lower()
        if mime.startswith(_BINARY_PREFIXES) or mime in _BINARY_TYPES:
            raise WebError(f"不支持的内容类型：{mime or '未知'}")

        charset = _charset_from(content_type) or "utf-8"
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")

        is_html = mime in ("text/html", "application/xhtml+xml") or (
                not mime and text[:1000].lstrip().lower().startswith(("<!doctype html", "<html"))
        )
        return FetchResult(
            url=url,
            final_url=final_url,
            status=status,
            content_type=content_type,
            charset=charset,
            text=text,
            is_html=is_html,
            truncated=truncated,
        )


def _charset_from(content_type: str) -> Optional[str]:
    match = re.search(r"charset=[\"']?([\w\-]+)", content_type, re.IGNORECASE)
    return match.group(1) if match else None


def _fallback_strip_tags(html: str) -> str:
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


__all__ = ["WebUtils", "WebError", "FetchResult"]
