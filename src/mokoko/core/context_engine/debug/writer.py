# -*- coding: UTF-8 -*-
"""上下文调试日志。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional


def write_context_debug(
        window: Any,
        context_id: Optional[str],
        directory: Optional[str],
) -> None:
    if directory is None:
        return
    try:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        record = {
            "time": time.time(),
            "context_id": context_id or "default",
            "messages": [message.to_dict() for message in window.get_messages()],
            "tools": window.tools,
            "statistic": window.statistic.model_dump(),
            "usage": window.usage.model_dump(),
        }
        with (path / "context_debug.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


__all__ = ["write_context_debug"]
