# -*- coding: UTF-8 -*-
"""轨迹记录：把流式事件写成 JSONL，供事后排查与评测。

两个概念要分清（agent-core 里也是分开的）：

- **output**：给用户看的结果——模型正文、最终回答、中断、错误；
- **trace**：给运维/评测看的执行细节——推理片段、工具调用、步数、耗时。

混在一起的后果是：想统计"工具失败率"要正则解析终端输出，
想给用户"只回答问题"却又得过滤掉一堆执行日志。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Union

from mokoko.core.single_agent.models.agent_stream_event import AgentStreamEvent

# 面向用户的输出；其余（推理、工具、步数）算轨迹。
OUTPUT_EVENT_TYPES = frozenset({
    "llm.delta", "final", "interrupt", "error", "resume.result",
})


def event_category(event_type: str) -> str:
    return "output" if event_type in OUTPUT_EVENT_TYPES else "trace"


class JsonlTraceWriter:
    """把事件逐行写成 JSONL，一行一个 JSON 对象。

    每行都带 ``run_id`` 和 ``category``：前者用来把一次运行（含跨进程恢复）
    的事件串起来，后者用来把输出和轨迹分开。
    """

    def __init__(
            self,
            path: Union[str, Path],
            run_id: Optional[str] = None,
            *,
            echo: bool = False,
    ):
        self.path = Path(path).expanduser()
        if self.path.parent and not self.path.parent.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.echo = echo
        self._handle = self.path.open("a", encoding="utf-8")

    def write(self, event: AgentStreamEvent, **extra: Any) -> None:
        record = {
            "ts": round(time.time(), 3),
            "run_id": self.run_id,
            "category": event_category(event.type),
            "type": event.type,
            "index": event.index,
            "payload": event.payload,
        }
        record.update(extra)
        self._write_record(record)

    def write_record(
            self,
            event_type: str,
            payload: Dict[str, Any],
            *,
            category: Optional[str] = None,
            index: int = 0,
    ) -> None:
        self._write_record({
            "ts": round(time.time(), 3),
            "run_id": self.run_id,
            "category": category or event_category(event_type),
            "type": event_type,
            "index": index,
            "payload": payload,
        })

    def _write_record(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False)
        self._handle.write(line + "\n")
        self._handle.flush()
        if self.echo:
            print(line, flush=True)

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()

    def __enter__(self) -> "JsonlTraceWriter":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()


__all__ = [
    "OUTPUT_EVENT_TYPES",
    "JsonlTraceWriter",
    "event_category",
]
