# -*- coding: UTF-8 -*-
"""edit_file 工具：对文本文件做精确替换。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from mokoko.core.foundation.tool import ToolOutput
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure


class EditFileTool(FileTool):
    """把文件里的 ``old_string`` 替换成 ``new_string``。

    约定（与 agent-core 的编辑工具保持一致）：

    - 默认要求 ``old_string`` 在文件中唯一匹配，避免误改；
    - 多处匹配时可以设置 ``replace_all=true``；
    - ``old_string`` 为空时，只用于创建新文件或写入空文件。
    """

    def __init__(self, base_dir: str | Path = ".", allow_outside: bool = False, read_tracker=None):
        super().__init__(
            build_file_card(
                name="edit_file",
                description=(
                    "精确修改文本文件：把 old_string 替换为 new_string。"
                    "默认只允许唯一匹配；有多处匹配时请提供更多上下文，"
                    "或设置 replace_all=true。old_string 为空时用于创建新文件。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "要修改的文件路径"},
                        "old_string": {
                            "type": "string",
                            "description": "要替换的原文。空字符串表示创建新文件或写入空文件",
                        },
                        "new_string": {"type": "string", "description": "替换后的新内容"},
                        "replace_all": {
                            "type": "boolean",
                            "description": "是否替换所有匹配项，默认 false",
                        },
                    },
                    "required": ["file_path", "old_string", "new_string"],
                },
                # 编辑是写操作，不参与并发，也不适合重试。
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

        old_string = inputs.get("old_string")
        new_string = inputs.get("new_string")
        if not isinstance(old_string, str) or not isinstance(new_string, str):
            return failure("old_string 和 new_string 必须是字符串")
        if old_string == new_string:
            return failure("old_string 与 new_string 相同，没有可修改的内容")

        path = self.utils.resolve(file_path)

        # 空 old_string：只允许创建新文件，或写入一个空文件。
        if old_string == "":
            return self._create_or_fill(path, new_string)

        if not path.exists():
            return failure(f"文件不存在：{path}")
        if not path.is_file():
            return failure(f"不是文件：{path}")
        state = self.utils.read_state(path)
        if state is None:
            return failure(f"修改前请先用 read_file 读取目标文件：{path}")
        if not self.utils.is_unchanged(path, state):
            self.utils.forget_read(path)
            return failure(f"文件在读取后已被修改，请重新 read_file 后再编辑：{path}")

        try:
            size = path.stat().st_size
            if size > self.utils.MAX_FILE_BYTES:
                return failure(
                    f"文件过大（{size} 字节，上限 {self.utils.MAX_FILE_BYTES} 字节），"
                    "请用 write_file 重写，或先用 read_file 定位范围"
                )
            raw = path.read_bytes()
        except OSError as exc:
            return failure(f"读取失败：{exc}")

        if b"\x00" in raw:
            return failure(f"看起来是二进制文件，不能编辑：{path}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return failure(f"不是 UTF-8 文本，不能编辑：{path}")

        count = text.count(old_string)
        if count == 0:
            return failure(
                "未找到 old_string，请先用 read_file 确认原文"
                "（注意空格、缩进和换行必须完全一致）"
            )

        replace_all = bool(inputs.get("replace_all", False))
        if count > 1 and not replace_all:
            return failure(
                f"old_string 匹配到 {count} 处，请提供更多上下文，"
                "或设置 replace_all=true 全部替换"
            )

        updated = text.replace(old_string, new_string)
        try:
            path.write_text(updated, encoding="utf-8", newline="")
        except OSError as exc:
            return failure(f"写入失败：{exc}")

        self.utils.record_written(path, content=updated)
        replaced = count if replace_all else 1
        return ToolOutput(success=True, data={"content": f"已修改 {path}\n替换 {replaced} 处"})

    def _create_or_fill(self, path: Path, new_string: str) -> ToolOutput:
        """处理 ``old_string`` 为空的情况：创建文件或写入空文件。"""
        existed = path.exists()
        if existed:
            if not path.is_file():
                return failure(f"不是文件：{path}")
            state = self.utils.read_state(path)
            if state is None:
                return failure(f"修改前请先用 read_file 读取目标文件：{path}")
            if not self.utils.is_unchanged(path, state):
                self.utils.forget_read(path)
                return failure(f"文件在读取后已被修改，请重新 read_file 后再编辑：{path}")
            try:
                if path.read_bytes():
                    return failure(
                        "old_string 为空时只能创建新文件或写入空文件；"
                        "要覆盖已有内容请使用 write_file"
                    )
            except OSError as exc:
                return failure(f"读取失败：{exc}")

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new_string, encoding="utf-8", newline="")
        except OSError as exc:
            return failure(f"写入失败：{exc}")

        self.utils.record_written(path, content=new_string)
        action = "已写入空文件" if existed else "已创建文件"
        line_count = len(new_string.splitlines())
        return ToolOutput(success=True, data={"content": f"{action} {path}\n共 {line_count} 行"})


__all__ = ["EditFileTool"]
