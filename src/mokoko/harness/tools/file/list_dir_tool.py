# -*- coding: UTF-8 -*-
"""list_dir 工具：列出目录下的文件与子目录。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure


class ListDirTool(FileTool):
    """列出目录内容，目录在前、文件在后。"""

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="list_dir",
                description="列出目录下的文件和子目录，目录在前、文件在后。",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "目录路径，默认当前工作目录"},
                        "show_hidden": {"type": "boolean", "description": "是否显示隐藏文件"},
                    },
                    "required": [],
                },
            ),
            base_dir,
            allow_outside,
            read_tracker,
        )

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        path = self.utils.resolve(str(inputs.get("path") or "."))
        if not path.exists():
            return failure(f"目录不存在：{path}")
        if not path.is_dir():
            return failure(f"不是目录：{path}")

        show_hidden = bool(inputs.get("show_hidden", False))
        entries = sorted(
            (item for item in path.iterdir() if show_hidden or not item.name.startswith(".")),
            key=lambda item: (not item.is_dir(), item.name.lower()),
        )
        if not entries:
            return ToolOutput(success=True, data={"content": "（空目录）"})

        rows = []
        for entry in entries[:self.utils.MAX_RESULTS]:
            if entry.is_dir():
                rows.append(f"目录  {entry.name}/")
            else:
                try:
                    size = entry.stat().st_size
                except OSError:
                    size = 0
                rows.append(f"文件  {size:>10}  {entry.name}")

        content = "\n".join(rows)
        if len(entries) > self.utils.MAX_RESULTS:
            content += f"\n…（还有 {len(entries) - self.utils.MAX_RESULTS} 项未显示）"
        return ToolOutput(success=True, data={"content": content})


__all__ = ["ListDirTool"]
