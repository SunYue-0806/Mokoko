# -*- coding: UTF-8 -*-
"""glob 工具：按 glob 模式查找文件。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure


class GlobTool(FileTool):
    """按 glob 模式查找文件，例如 ``**/*.py``。"""

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="glob",
                description="按 glob 模式查找文件，例如 `**/*.py` 或 `src/**/*.ts`。",
                parameters={
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "glob 模式，例如 **/*.py"},
                        "path": {"type": "string", "description": "搜索起始目录，默认当前工作目录"},
                    },
                    "required": ["pattern"],
                },
            ),
            base_dir,
            allow_outside,
            read_tracker,
        )

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        pattern = str(inputs.get("pattern") or "").strip()
        if not pattern:
            return failure("缺少 pattern")

        base = self.utils.resolve(str(inputs.get("path") or "."))
        if not base.exists():
            return failure(f"目录不存在：{base}")
        if not base.is_dir():
            return failure(f"不是目录：{base}")

        found = []
        for item in base.glob(pattern):
            if not item.is_file():
                continue
            relative = item.relative_to(base)
            if self.utils.SKIP_DIRS.intersection(relative.parts):
                continue
            found.append(item)

        if not found:
            return ToolOutput(success=True, data={"content": f"未找到匹配 '{pattern}' 的文件"})

        found.sort(key=lambda item: str(item))
        content = "\n".join(
            self.utils.display(item) for item in found[:self.utils.MAX_RESULTS]
        )
        if len(found) > self.utils.MAX_RESULTS:
            content += f"\n…（还有 {len(found) - self.utils.MAX_RESULTS} 个文件未显示）"
        return ToolOutput(success=True, data={"content": content})


__all__ = ["GlobTool"]
