# -*- coding: UTF-8 -*-
"""命令行工具的公共能力。

与 ``FileUtils`` 的分工：

- 路径解析复用 ``FileUtils``（workdir 同样需要 base_dir 和越界保护）；
- 这里只放 shell 相关的东西：危险命令表、超时/输出归一化、杀进程组。
"""

from __future__ import annotations

import os
import re
import shlex
import signal
from pathlib import Path
from typing import Iterable, List, Optional, Pattern, Tuple

from mokoko.harness.tools.file.file_utils import FileUtils, PathError


class ShellUtils:
    """命令行工具的公共配置与函数。"""

    # 默认超时 300 秒，最长 1 小时。
    DEFAULT_TIMEOUT = 300
    MAX_TIMEOUT = 3600
    # 默认最多保留 2 万个字符的输出，0 表示不限制。
    DEFAULT_MAX_OUTPUT = 20000
    # 外层超时比命令超时多留一点，用于杀进程和读残留输出。
    CALL_TIMEOUT_GRACE = 10

    # 只在命令开头（或 ; && || 之后）匹配，避免误伤 "echo shutdown" 这类普通文本。
    _START = r"(?:^|[;&|]\s*)"
    DANGEROUS_PATTERNS: Tuple[Tuple[Pattern[str], str], ...] = (
        (re.compile(_START + r"(?:sudo\s+)?rm\s+(?:-\S+\s+)*/(?:\s|$)"), "递归删除根目录"),
        (re.compile(_START + r"(?:sudo\s+)?mkfs(?:\.\w+)?\b"), "格式化文件系统"),
        (re.compile(_START + r"(?:sudo\s+)?dd\b[^\n]*\bof=/dev/(?:sd|nvme|hd)"), "直接写磁盘设备"),
        (re.compile(_START + r"(?:sudo\s+)?(?:shutdown|reboot|halt|poweroff)\b"), "关机或重启系统"),
        (re.compile(_START + r"(?:sudo\s+)?chmod\s+-R\s+777\s+/\s*$"), "修改根目录权限"),
        (re.compile(r":\s*\(\s*\)\s*\{[^}]*\|[^}]*&\s*\}\s*;\s*:"), "fork 炸弹"),
        (re.compile(r">\s*/dev/(?:sd|nvme|hd)\w*"), "覆盖磁盘设备"),
    )

    # 环境变量前缀，例如 FOO=bar cmd 里的 FOO=bar。
    _ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

    def __init__(
            self,
            base_dir: str | Path = ".",
            allow_outside: bool = False,
            allow_commands: Optional[Iterable[str]] = None,
            extra_deny_patterns: Optional[Iterable[str]] = None,
    ):
        self.files = FileUtils(base_dir, allow_outside)
        # 为空表示不启用允许列表；设置后只允许这些命令（取 basename）。
        self.allowed_commands = {
            os.path.basename(item.strip()) for item in (allow_commands or []) if item.strip()
        }
        # 内置危险命令 + 调用方追加的规则。
        self._deny: List[Tuple[Pattern[str], str]] = list(self.DANGEROUS_PATTERNS)
        for pattern in extra_deny_patterns or []:
            if pattern.strip():
                self._deny.append((re.compile(pattern), "自定义危险命令"))

    def resolve_workdir(self, raw: Optional[str]) -> Path:
        """解析并校验工作目录。"""
        path = self.files.resolve(str(raw or "."))
        if not path.exists():
            raise PathError(f"工作目录不存在：{path}")
        if not path.is_dir():
            raise PathError(f"不是目录：{path}")
        return path

    def check_command(self, command: str) -> Optional[str]:
        """命中危险命令或允许列表外命令时返回拒绝原因，否则返回 None。"""
        for pattern, reason in self._deny:
            if pattern.search(command):
                return reason
        if not self.allowed_commands:
            return None
        try:
            commands = [
                self._first_command(tokens) for tokens in self._split_segments(command)
            ]
        except ValueError as exc:
            return str(exc)
        for name in commands:
            if name and name not in self.allowed_commands:
                return f"命令 '{name}' 不在允许列表中"
        return None

    def _split_segments(self, command: str) -> List[List[str]]:
        """按 | || && ; 把命令拆成多段，每段单独检查首命令。"""
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError as exc:
            raise ValueError(f"命令解析失败：{exc}") from exc

        segments: List[List[str]] = []
        current: List[str] = []
        for token in tokens:
            if token in {"|", "||", "&&", ";", "&"}:
                if current:
                    segments.append(current)
                current = []
            else:
                current.append(token)
        if current:
            segments.append(current)
        return segments

    @classmethod
    def _first_command(cls, tokens: List[str]) -> Optional[str]:
        """取一段命令的首个命令名，跳过环境变量前缀和 sudo。"""
        index = 0
        while index < len(tokens) and cls._ENV_ASSIGN.match(tokens[index]):
            index += 1
        if index < len(tokens) and tokens[index] == "sudo":
            index += 1
        if index >= len(tokens):
            return None
        return os.path.basename(tokens[index])

    @classmethod
    def resolve_timeout(cls, raw: object) -> int:
        """把 timeout 夹取到 [1, MAX_TIMEOUT]；非法值回落到默认值。"""
        if raw in (None, ""):
            value = cls.DEFAULT_TIMEOUT
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = cls.DEFAULT_TIMEOUT
        return max(1, min(value, cls.MAX_TIMEOUT))

    @classmethod
    def resolve_max_output(cls, raw: object) -> int:
        """把 max_output_chars 归一化；0 表示不限制，其余最小 200。"""
        if raw in (None, ""):
            value = cls.DEFAULT_MAX_OUTPUT
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                value = cls.DEFAULT_MAX_OUTPUT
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
            f"…（省略 {omitted} 个字符，可用 max_output_chars 调整上限）…\n"
            f"{text[-tail:]}"
        )
        return text, omitted

    @staticmethod
    async def terminate(process) -> None:
        """杀掉整个进程组，避免命令留下后台子进程。"""
        if process.returncode is not None:
            return
        try:
            if os.name != "nt":
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            else:
                process.kill()
        except (ProcessLookupError, PermissionError):
            pass


__all__ = ["ShellUtils"]
