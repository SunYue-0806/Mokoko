# -*- coding: UTF-8 -*-
"""命令行工具包。

当前只有一个 ``bash`` 工具：执行 shell 命令、收集输出、处理超时。
后续要加 PowerShell / 后台任务时，可以按同样的结构扩展：

    shell/
    ├── shell_utils.py     ShellUtils：危险命令、超时、截断、杀进程组
    ├── bash_tool.py       bash
    └── powershell_tool.py （未来）
"""

from pathlib import Path
from typing import List

from mokoko.core.foundation.tool import Tool
from mokoko.harness.tools.shell.bash_tool import BashTool
from mokoko.harness.tools.shell.shell_utils import ShellUtils


def create_shell_tools(
        base_dir: str | Path = ".",
        allow_outside: bool = False,
        allow_commands=None,
        extra_deny_patterns=None,
) -> List[Tool]:
    """一次性创建命令行工具，方便直接注册。"""
    return [BashTool(base_dir, allow_outside, allow_commands, extra_deny_patterns)]


__all__ = ["BashTool", "ShellUtils", "create_shell_tools"]
