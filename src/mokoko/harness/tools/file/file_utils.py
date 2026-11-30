# -*- coding: UTF-8 -*-
"""文件工具的公共函数集合。

这里只放与某个具体工具无关的纯操作：路径解析、目录遍历、文本读取、
文件名 glob 匹配。各个文件工具通过组合一个 ``FileUtils`` 实例来复用它们，
避免把同样的代码抄四遍。
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Iterator, List, Optional

from mokoko.harness.tools.file.read_tracker import (
    DEFAULT_READ_TRACKER,
    FileReadState,
    ReadTracker,
)


class PathError(ValueError):
    """路径不合法（例如越出工作目录），属于用户输入错误。"""


class FileUtils:
    """文件工具的公共配置与函数。

    一个工具实例持有一个 ``FileUtils``，因此 base_dir、越界策略、
    大小限制天然保持一致。
    """

    # 单次读取 / 搜索的文件大小上限
    MAX_FILE_BYTES = 256 * 1024
    # 单次最多返回的读取行数、目录项、查找结果
    MAX_READ_LINES = 2000
    MAX_RESULTS = 500
    # 遍历时跳过的"非源码"目录
    SKIP_DIRS = frozenset({
        ".git", ".venv", "venv", "__pycache__", "node_modules",
        ".idea", ".ruff_cache", ".mypy_cache", "dist", "build",
    })

    def __init__(
            self,
            base_dir: str | Path = ".",
            allow_outside: bool = False,
            read_tracker: Optional[ReadTracker] = None,
    ):
        self.base_dir = Path(base_dir).expanduser().resolve()
        self.allow_outside = allow_outside
        self.read_tracker = read_tracker or DEFAULT_READ_TRACKER

    def resolve(self, raw: str, default: str = ".") -> Path:
        """把用户给的路径解析成绝对路径，并做一次越界检查。"""
        path = Path((raw or default).strip()).expanduser()
        resolved = path.resolve() if path.is_absolute() else (self.base_dir / path).resolve()
        if not self.allow_outside:
            try:
                resolved.relative_to(self.base_dir)
            except ValueError as exc:
                raise PathError(
                    f"路径越界：'{resolved}' 不在工作目录 '{self.base_dir}' 内"
                ) from exc
        return resolved

    def display(self, path: Path) -> str:
        """尽量用相对路径展示，读起来更短。"""
        try:
            return path.relative_to(self.base_dir).as_posix()
        except ValueError:
            return str(path)

    def read_state(self, path: Path) -> Optional[FileReadState]:
        """取这个文件的已读状态（区间、快照、mtime）。"""
        return self.read_tracker.get(path)

    def is_read(self, path: Path) -> bool:
        """这个文件是否至少被 read_file 读过一次。"""
        return self.read_tracker.is_read(path)

    def is_fully_read(self, path: Path) -> bool:
        """这个文件是否已经被完整读过。"""
        return self.read_tracker.is_fully_read(path)

    def record_read(
            self,
            path: Path,
            *,
            mtime_ns: int,
            size_bytes: int,
            start_line: int,
            end_line: int,
            total_lines: int,
            content: Optional[str] = None,
    ) -> FileReadState:
        """记录一次读取的区间和快照。"""
        return self.read_tracker.record_read(
            path,
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
            start_line=start_line,
            end_line=end_line,
            total_lines=total_lines,
            content=content,
        )

    def record_written(self, path: Path, *, content: str) -> None:
        """写入/编辑成功后重置为"全文已读"。"""
        try:
            stat = path.stat()
        except OSError:
            self.read_tracker.forget(path)
            return
        self.read_tracker.mark_written(
            path,
            content=content,
            mtime_ns=stat.st_mtime_ns,
            size_bytes=stat.st_size,
        )

    def forget_read(self, path: Path) -> None:
        self.read_tracker.forget(path)

    def is_unchanged(self, path: Path, state: FileReadState) -> bool:
        """文件自读取以来是否没有变化。

        先比 mtime/size（快路径）；不一致时再用内容快照确认，
        避免"只是 touch 了一下"导致误判为冲突。
        """
        try:
            stat = path.stat()
        except OSError:
            return False
        if state.mtime_ns == stat.st_mtime_ns and state.size_bytes == stat.st_size:
            return True
        if state.content is None:
            return False
        try:
            return path.read_text(encoding="utf-8", errors="replace") == state.content
        except OSError:
            return False

    def iter_files(self, root: Path) -> Iterator[Path]:
        """遍历目录下的普通文件，跳过 SKIP_DIRS 中的目录。"""
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(name for name in dirnames if name not in self.SKIP_DIRS)
            for filename in sorted(filenames):
                yield Path(dirpath) / filename

    def read_text_lines(self, path: Path) -> Optional[List[str]]:
        """读取文本文件的行；二进制、超大、无权限的文件返回 None。"""
        try:
            if path.stat().st_size > self.MAX_FILE_BYTES:
                return None
            raw = path.read_bytes()
        except OSError:
            return None
        # 含 NUL 字节的内容基本可以判定为二进制文件，跳过。
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="replace").splitlines()

    @staticmethod
    def match_glob(name: str, pattern: Optional[str]) -> bool:
        """按 glob 过滤文件名，支持 ``*.{ts,tsx}`` 这种简单花括号写法。"""
        if not pattern:
            return True
        patterns = [pattern]
        if "{" in pattern and "}" in pattern:
            head, _, rest = pattern.partition("{")
            body, _, tail = rest.partition("}")
            if body:
                patterns = [f"{head}{part}{tail}" for part in body.split(",")]
        return any(fnmatch.fnmatch(name, item) for item in patterns)


__all__ = ["FileUtils", "PathError"]
