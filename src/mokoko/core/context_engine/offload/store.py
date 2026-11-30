# -*- coding: UTF-8 -*-
"""工具结果 / 消息的 offload 存储。

把大段内容写到 workspace，上下文里只保留 handle；需要时可以 reload。
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Dict, Optional, Union


class OffloadStore:
    """进程内 + 文件落盘的 offload 存储。"""

    def __init__(self, directory: Optional[Union[str, Path]] = None):
        self.directory = Path(directory) if directory else Path(
            tempfile.mkdtemp(prefix="mokoko-context-")
        )
        self._memory: Dict[str, str] = {}

    def save(self, content: str) -> str:
        handle = hashlib.sha1(content.encode("utf-8")).hexdigest()[:16]
        self._memory[handle] = content
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            (self.directory / f"{handle}.txt").write_text(content, encoding="utf-8")
        except OSError:
            pass
        return handle

    def reload(self, handle: str) -> Optional[str]:
        if handle in self._memory:
            return self._memory[handle]
        path = self.directory / f"{handle}.txt"
        if not path.exists():
            return None
        content = path.read_text(encoding="utf-8")
        self._memory[handle] = content
        return content

    def exists(self, handle: str) -> bool:
        return handle in self._memory or (self.directory / f"{handle}.txt").exists()


__all__ = ["OffloadStore"]
