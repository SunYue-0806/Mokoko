# -*- coding: UTF-8 -*-
"""Session checkpointer：把 Session 快照保存到内存或 JSON 文件。"""

from __future__ import annotations

import copy
import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Optional, Union


class Checkpointer(ABC):
    """Session 快照存储接口。"""

    @abstractmethod
    def save(self, session: Any) -> None:
        ...

    @abstractmethod
    def load(self, session_id: str) -> Optional[Any]:
        ...

    @abstractmethod
    def exists(self, session_id: str) -> bool:
        ...

    @abstractmethod
    def delete(self, session_id: str) -> bool:
        ...


class InMemoryCheckpointer(Checkpointer):
    """进程内保存 Session 快照。"""

    def __init__(self) -> None:
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def save(self, session: Any) -> None:
        self._sessions[session.get_session_id()] = copy.deepcopy(session.to_dict())

    def load(self, session_id: str) -> Optional[Any]:
        payload = self._sessions.get(session_id)
        if payload is None:
            return None
        from mokoko.core.session.session import Session

        session = Session.from_dict(copy.deepcopy(payload))
        session.attach_checkpointer(self)
        return session

    def exists(self, session_id: str) -> bool:
        return session_id in self._sessions

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


class JsonFileCheckpointer(Checkpointer):
    """每个 Session 保存成一个 JSON 文件。"""

    def __init__(self, directory: Union[str, Path] = ".mokoko_sessions"):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe_id = session_id.replace("/", "_").replace("\\", "_")
        return self.directory / f"{safe_id}.json"

    def save(self, session: Any) -> None:
        path = self._path(session.get_session_id())
        path.write_text(
            json.dumps(session.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load(self, session_id: str) -> Optional[Any]:
        path = self._path(session_id)
        if not path.exists():
            return None
        from mokoko.core.session.session import Session

        payload = json.loads(path.read_text(encoding="utf-8"))
        session = Session.from_dict(payload)
        session.attach_checkpointer(self)
        return session

    def exists(self, session_id: str) -> bool:
        return self._path(session_id).exists()

    def delete(self, session_id: str) -> bool:
        path = self._path(session_id)
        if not path.exists():
            return False
        path.unlink()
        return True


class NoopCheckpointer(Checkpointer):
    """不保存任何东西的 checkpointer。"""

    def save(self, session: Any) -> None:
        return None

    def load(self, session_id: str) -> Optional[Any]:
        return None

    def exists(self, session_id: str) -> bool:
        return False

    def delete(self, session_id: str) -> bool:
        return False


__all__ = [
    "Checkpointer",
    "InMemoryCheckpointer",
    "JsonFileCheckpointer",
    "NoopCheckpointer",
]
