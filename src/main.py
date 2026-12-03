# -*- coding: UTF-8 -*-
"""兼容入口：真正的 CLI 在 ``mokoko/cli.py``。

保留这个文件是为了让 ``.venv/bin/python src/main.py`` 继续可用；
推荐使用安装后的命令 ``mokoko`` 或 ``python -m mokoko.cli``。
"""

from mokoko.cli import main

if __name__ == "__main__":
    main()
