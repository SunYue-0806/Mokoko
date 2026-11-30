# -*- coding: UTF-8 -*-
"""grep 工具：按正则表达式搜索文件内容。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure


class GrepTool(FileTool):
    """按正则表达式搜索文件内容，支持内容/文件列表/计数三种输出。"""

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="grep",
                description=(
                    "按正则表达式搜索文件内容，返回 '路径:行号:内容' 格式的命中行。"
                    "可以用 glob 限定文件范围，也可以只输出文件列表或计数。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "正则表达式"},
                        "path": {"type": "string", "description": "搜索路径（文件或目录），默认当前目录"},
                        "glob": {"type": "string", "description": "文件名过滤，例如 *.py 或 *.{ts,tsx}"},
                        "ignore_case": {"type": "boolean", "description": "是否忽略大小写"},
                        "output_mode": {
                            "type": "string",
                            "enum": ["content", "files_with_matches", "count"],
                            "description": "输出模式：命中行 / 命中文件 / 命中数量，默认 content",
                        },
                        "context": {
                            "type": "integer",
                            "description": "每个命中的前后上下文行数，仅在 content 模式生效",
                        },
                        "head_limit": {
                            "type": "integer",
                            "description": "最多返回多少条记录，0 表示不限，默认 250",
                        },
                        "offset": {
                            "type": "integer",
                            "description": "跳过前多少条记录，默认 0",
                        },
                    },
                    "required": ["pattern"],
                },
            ),
            base_dir,
            allow_outside,
            read_tracker,
        )

    def _search_file(
            self,
            path: Path,
            regex: re.Pattern,
            context: int,
    ) -> Tuple[List[Tuple[int, bool, str]], int]:
        """搜索单个文件，返回 (行号, 是否命中, 内容) 列表和命中总数。"""
        lines = self.utils.read_text_lines(path)
        if lines is None:
            return [], 0

        hit_indexes = [index for index, line in enumerate(lines) if regex.search(line)]
        if not hit_indexes:
            return [], 0

        # 把命中行和上下文行合并，用布尔值区分"命中"与"上下文"。
        picked: Dict[int, bool] = {}
        for index in hit_indexes:
            start = max(0, index - context)
            end = min(len(lines), index + context + 1)
            for line_no in range(start, end):
                picked[line_no] = picked.get(line_no, False) or line_no == index

        records = [(line_no, is_hit, lines[line_no]) for line_no, is_hit in sorted(picked.items())]
        return records, len(hit_indexes)

    def _run(self, inputs: Dict[str, Any]) -> ToolOutput:
        pattern = str(inputs.get("pattern") or "")
        if not pattern:
            return failure("缺少 pattern")

        flags = re.IGNORECASE if inputs.get("ignore_case") else 0
        try:
            regex = re.compile(pattern, flags)
        except re.error as exc:
            return failure(f"正则表达式无效：{exc}")

        target = self.utils.resolve(str(inputs.get("path") or "."))
        if not target.exists():
            return failure(f"路径不存在：{target}")

        output_mode = str(inputs.get("output_mode") or "content")
        if output_mode not in ("content", "files_with_matches", "count"):
            return failure(f"不支持的 output_mode：{output_mode}")

        context = max(0, int(inputs.get("context") or 0))
        head_limit = max(
            0,
            int(inputs.get("head_limit")) if inputs.get("head_limit") is not None else 250,
        )
        offset = max(0, int(inputs.get("offset") or 0))

        glob_filter = inputs.get("glob")
        files = [target] if target.is_file() else self.utils.iter_files(target)

        # content 模式按行收集；另外两种模式按文件收集。
        records: List[str] = []
        total = 0
        for file_path in files:
            if target.is_dir() and not self.utils.match_glob(file_path.name, glob_filter):
                continue
            hits, hit_count = self._search_file(file_path, regex, context)
            if not hits:
                continue
            display = self.utils.display(file_path)
            total += hit_count
            if output_mode == "content":
                for line_no, is_hit, text in hits:
                    separator = ":" if is_hit else "-"
                    records.append(f"{display}{separator}{line_no + 1}{separator}{text}")
            elif output_mode == "count":
                records.append(f"{display}: {hit_count}")
            else:
                records.append(display)

        if not records:
            return ToolOutput(success=True, data={"content": f"未找到匹配 '{pattern}' 的内容"})

        page = records[offset: offset + head_limit] if head_limit > 0 else records[offset:]
        content = "\n".join(page)
        if len(records) > offset + len(page):
            content += f"\n…（还有 {len(records) - offset - len(page)} 条未显示，可调大 head_limit）"
        if output_mode == "content":
            content = f"共 {total} 处命中\n{content}"
        return ToolOutput(success=True, data={"content": content})


__all__ = ["GrepTool"]
