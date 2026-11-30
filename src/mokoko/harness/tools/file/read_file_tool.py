# -*- coding: UTF-8 -*-
"""read_file 工具：按行号读取文本文件。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure
from mokoko.harness.tools.file.file_utils import FileUtils


class ReadFileTool(FileTool):
    """读取文本文件，按 ``行号<TAB>内容`` 的形式返回指定范围。"""

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="read_file",
                description=(
                    "读取文本文件的内容，按行号返回。适合查看源码、配置和日志；"
                    "超大文件会被拒绝，可先用 grep 定位需要查看的部分。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "要读取的文件路径"},
                        "offset": {
                            "type": "integer",
                            "description": "起始行号（从 0 开始），默认 0",
                        },
                        "limit": {
                            "type": "integer",
                            "description": f"最多读取多少行，默认 {FileUtils.MAX_READ_LINES}",
                        },
                    },
                    "required": ["file_path"],
                },
            ),
            base_dir,
            allow_outside,
            read_tracker,
        )

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        file_path = str(inputs.get("file_path") or "").strip()
        if not file_path:
            return failure("缺少 file_path")

        path = self.utils.resolve(file_path)
        if not path.exists():
            return failure(f"文件不存在：{path}")
        if not path.is_file():
            return failure(f"不是文件：{path}")

        size = path.stat().st_size
        if size > self.utils.MAX_FILE_BYTES:
            return failure(
                f"文件过大（{size} 字节，上限 {self.utils.MAX_FILE_BYTES} 字节）："
                "请先用 grep 定位需要查看的部分"
            )

        raw_text = path.read_text(encoding="utf-8", errors="replace")
        lines = raw_text.splitlines()
        stat = path.stat()
        if not lines:
            self.utils.record_read(
                path,
                mtime_ns=stat.st_mtime_ns,
                size_bytes=stat.st_size,
                start_line=1,
                end_line=0,
                total_lines=0,
                content=raw_text,
            )
            return ToolOutput(success=True, data={"content": "（空文件）"})

        offset = max(0, int(inputs.get("offset") or 0))
        limit = int(inputs.get("limit") or self.utils.MAX_READ_LINES)
        limit = max(1, min(limit, self.utils.MAX_READ_LINES))
        if offset >= len(lines):
            return failure(f"offset={offset} 超出文件行数（共 {len(lines)} 行）")

        selected = lines[offset:offset + limit]
        # 记录本次读到的行区间，供 write_file 判断是否看全全文。
        self.utils.record_read(
            path,
            mtime_ns=stat.st_mtime_ns,
            size_bytes=stat.st_size,
            start_line=offset + 1,
            end_line=offset + len(selected),
            total_lines=len(lines),
            content=raw_text,
        )
        content = "\n".join(
            f"{offset + index + 1:>6}\t{line}" for index, line in enumerate(selected)
        )
        if offset + limit < len(lines):
            content += f"\n…（已截断，共 {len(lines)} 行；可调大 offset 继续读取）"
        return ToolOutput(success=True, data={"content": content})


__all__ = ["ReadFileTool"]
