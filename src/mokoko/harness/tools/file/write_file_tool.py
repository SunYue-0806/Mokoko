# -*- coding: UTF-8 -*-
"""write_file 工具：创建或覆盖文本文件。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure


class WriteFileTool(FileTool):
    """写入文本文件：不存在则创建，存在则覆盖。"""

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="write_file",
                description=(
                    "创建或覆盖文本文件，会自动创建缺失的父目录。"
                    "覆盖后原内容无法恢复，写之前请确认目标路径和内容。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "要写入的文件路径"},
                        "content": {"type": "string", "description": "要写入的完整内容"},
                    },
                    "required": ["file_path", "content"],
                },
                # 写操作会改共享状态，不参与并发，也不适合重试。
                parallel_safe=False,
                idempotent=False,
            ),
            base_dir,
            allow_outside,
            read_tracker,
        )

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        file_path = str(inputs.get("file_path") or "").strip()
        if not file_path:
            return failure("缺少 file_path")

        content = inputs.get("content")
        if not isinstance(content, str):
            return failure("content 必须是字符串")

        path = self.utils.resolve(file_path)
        if path.exists() and path.is_dir():
            return failure(f"目标是一个目录，不能写入：{path}")
        if path.exists():
            state = self.utils.read_state(path)
            if state is None:
                return failure(f"写操作前请先用 read_file 读取目标文件：{path}")
            if not state.is_fully_read:
                resume = state.first_unread_offset()
                return failure(
                    f"文件尚未完整读取（已读 {state.lines_read}/{state.total_lines} 行），"
                    f"请先用 read_file offset={resume} 继续读取，覆盖全文后再写。"
                )
            if not self.utils.is_unchanged(path, state):
                self.utils.forget_read(path)
                return failure(f"文件在读取后已被修改，请重新 read_file 后再写：{path}")

        try:
            # 自动建父目录，省得模型先调一次 list_dir 去确认。
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="")
        except OSError as exc:
            return failure(f"写入失败：{exc}")

        # 刚写入的内容就是当前全文，后续可以直接改。
        self.utils.record_written(path, content=content)
        line_count = len(content.splitlines())
        return ToolOutput(
            success=True,
            data={
                "content": (
                    f"已写入 {path}\n"
                    f"共 {line_count} 行、{len(content.encode('utf-8'))} 字节"
                )
            },
        )


__all__ = ["WriteFileTool"]
