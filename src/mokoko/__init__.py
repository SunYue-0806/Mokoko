# -*- coding: UTF-8 -*-
"""Mokoko：一个从零搭建的最小 Agent 框架。"""

from __future__ import annotations

from typing import Optional

__version__ = "0.1.0"


def main(argv: Optional[list[str]] = None) -> None:
    """兼容旧入口；真正的实现是 ``mokoko.cli.main``。"""
    # 延迟导入：cli 会拉起 core/harness，放在模块顶层会形成循环导入。
    from mokoko.cli import main as cli_main

    cli_main(argv)


__all__ = ["main", "__version__"]
