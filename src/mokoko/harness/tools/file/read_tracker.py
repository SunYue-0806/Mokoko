# -*- coding: UTF-8 -*-
"""已读文件状态跟踪：写操作前的安全检查依据。

比"只记住路径"更进一步，每个文件记录：

- ``mtime_ns`` / ``size_bytes``：读取时的修改时间和大小，用于发现外部修改；
- ``read_ranges``：已经读过的行区间（1-indexed、已合并），用于判断
  ``write_file`` 是否把全文都看过了；
- ``content``：读取时的全文快照，用于在 mtime/size 变化时确认内容是否真的变了。

规则：

- ``edit_file`` 只要求"读过至少一次"，因为替换前会重新读取当前内容再匹配；
- ``write_file`` 是整文件覆盖，要求已读区间覆盖 ``[1, total_lines]``，
  避免用部分阅读覆盖掉未读内容；
- 文件在读取后如果被外部修改，已读状态作废，必须重新 ``read_file``。
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

PathLike = Union[str, Path]
Range = Tuple[int, int]


def _key(path: PathLike) -> str:
    """把路径归一化成稳定的 key，避免 ./a、a、绝对路径被当成三个文件。"""
    return os.path.normcase(os.path.abspath(str(path)))


def _merge_range(ranges: List[Range], new: Range) -> List[Range]:
    """把新区间合并进已排序、互不重叠的区间列表。"""
    merged: List[List[int]] = []
    for start, end in sorted([*ranges, new]):
        if not merged or start > merged[-1][1] + 1:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return [(start, end) for start, end in merged]


def _ranges_cover(ranges: List[Range], low: int, high: int) -> bool:
    """区间并集是否完整覆盖 [low, high]。"""
    covered = low - 1
    for start, end in sorted(ranges):
        if start > covered + 1:
            return False
        covered = max(covered, end)
        if covered >= high:
            return True
    return covered >= high


@dataclass
class FileReadState:
    """某个文件在一次或多次读取后的状态。"""

    mtime_ns: int
    size_bytes: int
    total_lines: int
    read_ranges: List[Range] = field(default_factory=list)
    content: Optional[str] = None

    @property
    def is_fully_read(self) -> bool:
        """全文是否都读过（空文件视为已读全）。"""
        if self.total_lines <= 0:
            return True
        return _ranges_cover(self.read_ranges, 1, self.total_lines)

    @property
    def lines_read(self) -> int:
        """已读行数（区间长度之和）。"""
        return sum(end - start + 1 for start, end in self.read_ranges)

    def first_unread_offset(self) -> int:
        """第一条未读行的 0-based offset，可直接传给 read_file。"""
        covered = 0
        for start, end in sorted(self.read_ranges):
            if start > covered + 1:
                break
            covered = max(covered, end)
        return covered


class ReadTracker:
    """进程内的"已读文件状态"表，线程安全。

    默认所有文件工具共享一个实例；多 agent / 多 session 场景可以各建一个。
    """

    def __init__(self) -> None:
        self._states: Dict[str, FileReadState] = {}
        self._lock = threading.Lock()

    def get(self, path: PathLike) -> Optional[FileReadState]:
        with self._lock:
            return self._states.get(_key(path))

    def is_read(self, path: PathLike) -> bool:
        with self._lock:
            return _key(path) in self._states

    def is_fully_read(self, path: PathLike) -> bool:
        state = self.get(path)
        return state is not None and state.is_fully_read

    def record_read(
            self,
            path: PathLike,
            *,
            mtime_ns: int,
            size_bytes: int,
            start_line: int,
            end_line: int,
            total_lines: int,
            content: Optional[str] = None,
    ) -> FileReadState:
        """记录一次读取：合并区间，必要时保存全文快照。

        Args:
            path: 文件路径。
            mtime_ns: 读取时的修改时间（纳秒）。
            size_bytes: 读取时的文件大小。
            start_line: 本次读取的起始行（1-indexed，闭区间）。
            end_line: 本次读取的结束行（1-indexed，闭区间）；小于 start_line 表示没读到行。
            total_lines: 文件总行数。
            content: 读取到的全文内容（用于过期时比对；不传则沿用旧快照）。
        """
        key = _key(path)
        with self._lock:
            state = self._states.get(key)
            # 文件在两次读取之间被外部改过：旧区间和快照都作废。
            if state is not None and (
                    state.mtime_ns != mtime_ns or state.size_bytes != size_bytes
            ):
                state = None

            ranges = list(state.read_ranges) if state else []
            if total_lines > 0 and end_line >= start_line:
                ranges = _merge_range(ranges, (start_line, end_line))

            new_state = FileReadState(
                mtime_ns=mtime_ns,
                size_bytes=size_bytes,
                total_lines=total_lines,
                read_ranges=ranges,
                content=content if content is not None else (state.content if state else None),
            )
            self._states[key] = new_state
            return new_state

    def mark_written(
            self,
            path: PathLike,
            *,
            content: str,
            mtime_ns: int,
            size_bytes: int,
    ) -> FileReadState:
        """写入/编辑成功后登记为"全文已读"，后续可以直接继续修改。"""
        total_lines = len(content.splitlines())
        state = FileReadState(
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
            total_lines=total_lines,
            read_ranges=[(1, total_lines)] if total_lines > 0 else [],
            content=content,
        )
        with self._lock:
            self._states[_key(path)] = state
        return state

    def forget(self, path: PathLike) -> None:
        with self._lock:
            self._states.pop(_key(path), None)

    def clear(self) -> None:
        with self._lock:
            self._states.clear()


# 默认共享实例：create_file_tools / 读写工厂不传 tracker 时共享状态，
# 保证"读 → 写"能串起来。
DEFAULT_READ_TRACKER = ReadTracker()


__all__ = ["FileReadState", "ReadTracker", "DEFAULT_READ_TRACKER"]
