# -*- coding: UTF-8 -*-
"""文件工具包：一个工具一个文件，公共逻辑集中在两处。

目录结构::

    file/
    ├── file_utils.py         路径解析、目录遍历、文本读取、glob 匹配（FileUtils）
    ├── base.py               卡片工厂、失败结果、异步外壳（FileTool）
    ├── read_tracker.py       已读状态：区间、快照、过期检测（ReadTracker）
    ├── read_file_tool.py     read_file
    ├── list_dir_tool.py      list_dir
    ├── glob_tool.py          glob
    ├── grep_tool.py          grep
    ├── write_file_tool.py    write_file
    └── edit_file_tool.py     edit_file

命名约定：工具文件统一以 ``_tool.py`` 结尾；``base`` / ``file_utils``
这类不含具体工具的模块保持普通命名。

新增一个文件工具只需要三步：

1. 在 ``file/`` 下新建 ``<工具名>_tool.py``，写一个继承 ``FileTool`` 的类；
2. 实现同步的 ``_run``，需要公共能力时用 ``self.utils``；
3. 在下面导出类，并加进对应的工具工厂。
"""

from pathlib import Path
from typing import List

from mokoko.core.foundation.tool import Tool
from mokoko.harness.tools.file.base import FileTool, build_file_card, failure
from mokoko.harness.tools.file.edit_file_tool import EditFileTool
from mokoko.harness.tools.file.file_utils import FileUtils, PathError
from mokoko.harness.tools.file.glob_tool import GlobTool
from mokoko.harness.tools.file.grep_tool import GrepTool
from mokoko.harness.tools.file.list_dir_tool import ListDirTool
from mokoko.harness.tools.file.read_file_tool import ReadFileTool
from mokoko.harness.tools.file.read_tracker import (
    DEFAULT_READ_TRACKER,
    FileReadState,
    ReadTracker,
)
from mokoko.harness.tools.file.write_file_tool import WriteFileTool


def create_read_only_tools(
        base_dir: str | Path = ".",
        allow_outside: bool = False,
        read_tracker=None,
) -> List[Tool]:
    """一次性创建只读文件工具，方便直接注册。

    Example::

        registry = ToolRegistry()
        registry.register_all(*create_read_only_tools("."))
    """
    return [
        ReadFileTool(base_dir, allow_outside, read_tracker),
        ListDirTool(base_dir, allow_outside, read_tracker),
        GlobTool(base_dir, allow_outside, read_tracker),
        GrepTool(base_dir, allow_outside, read_tracker),
    ]


def create_write_tools(
        base_dir: str | Path = ".",
        allow_outside: bool = False,
        read_tracker=None,
) -> List[Tool]:
    """一次性创建写操作文件工具（写文件、改文件）。"""
    return [
        WriteFileTool(base_dir, allow_outside, read_tracker),
        EditFileTool(base_dir, allow_outside, read_tracker),
    ]


def create_file_tools(
        base_dir: str | Path = ".",
        allow_outside: bool = False,
        read_tracker=None,
) -> List[Tool]:
    """一次性创建全部文件工具，并共享同一个 read_tracker。"""
    return [
        *create_read_only_tools(base_dir, allow_outside, read_tracker),
        *create_write_tools(base_dir, allow_outside, read_tracker),
    ]


__all__ = [
    "FileTool",
    "FileUtils",
    "PathError",
    "FileReadState",
    "ReadTracker",
    "DEFAULT_READ_TRACKER",
    "build_file_card",
    "failure",
    "ReadFileTool",
    "ListDirTool",
    "GlobTool",
    "GrepTool",
    "WriteFileTool",
    "EditFileTool",
    "create_read_only_tools",
    "create_write_tools",
    "create_file_tools",
]
