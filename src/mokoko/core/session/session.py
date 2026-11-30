# -*- coding: UTF-8 -*-
"""最小 Session：保存多轮消息、状态和环境变量。

参考 agent-core ``session/agent.py``，但只保留：

- ``session_id``；
- 消息历史（``BaseMessage`` 列表）；
- 键值状态（``state``）与环境变量（``envs``）；
- JSON 序列化/反序列化，方便以后接 checkpointer；
- 进程内 ``SessionStore``。

不做：checkpointer、stream writer、KV cache、tracer、interaction。
"""

from __future__ import annotations

import copy
import json
import time
import uuid
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Union

from mokoko.core.foundation.llm import BaseMessage, Message

if TYPE_CHECKING:
    from mokoko.core.session.checkpointer import Checkpointer

MessageLike = Union[BaseMessage, List[BaseMessage]]


class Session:
    """一次会话的轻量容器。"""

    def __init__(
            self,
            session_id: Optional[str] = None,
            *,
            envs: Optional[Dict[str, Any]] = None,
            metadata: Optional[Dict[str, Any]] = None,
            checkpointer: Optional["Checkpointer"] = None,
    ):
        self._session_id = session_id or uuid.uuid4().hex
        self._checkpointer = checkpointer
        self._messages: List[BaseMessage] = []
        self._state: Dict[str, Any] = {}
        self._envs: Dict[str, Any] = dict(envs or {})
        self._metadata: Dict[str, Any] = dict(metadata or {})
        self._created_at = time.time()

    # ---- identity -------------------------------------------------
    def get_session_id(self) -> str:
        return self._session_id

    def get_created_at(self) -> float:
        return self._created_at

    # ---- lifecycle / checkpoint -----------------------------------
    def attach_checkpointer(self, checkpointer: "Checkpointer") -> None:
        self._checkpointer = checkpointer

    def has_checkpointer(self) -> bool:
        return self._checkpointer is not None

    def pre_run(self, inputs: Any = None) -> "Session":
        """运行前钩子；当前只返回自身，保留扩展点。"""
        return self

    def post_run(self) -> "Session":
        """运行结束后提交一次 checkpoint。"""
        self.commit()
        return self

    def commit(self) -> None:
        """如果绑定了 checkpointer，保存当前 Session 快照。"""
        if self._checkpointer is not None:
            self._checkpointer.save(self)

    # ---- messages -------------------------------------------------
    def get_messages(self, size: Optional[int] = None) -> List[BaseMessage]:
        if size is None:
            return list(self._messages)
        if size <= 0:
            return []
        return list(self._messages[-size:])

    def set_messages(self, messages: List[BaseMessage]) -> None:
        self._messages = list(messages)

    def add_messages(self, message: MessageLike) -> List[BaseMessage]:
        if isinstance(message, list):
            self._messages.extend(message)
        else:
            self._messages.append(message)
        return list(self._messages)

    def clear_messages(self) -> None:
        self._messages.clear()

    def __len__(self) -> int:
        return len(self._messages)

    def __bool__(self) -> bool:
        # 空 Session 也是一个有效对象，避免 `session or create_agent_session()`
        # 因为 len()==0 而意外新建会话。
        return True

    # ---- state / envs ---------------------------------------------
    def get_state(self, key: Optional[str] = None) -> Any:
        if key is None:
            return copy.deepcopy(self._state)
        return copy.deepcopy(self._state.get(key))

    def update_state(self, data: Dict[str, Any]) -> None:
        self._state.update(data)

    def dump_state(self) -> Dict[str, Any]:
        return copy.deepcopy(self._state)

    def get_env(self, key: str, default: Any = None) -> Any:
        return self._envs.get(key, default)

    def get_envs(self) -> Dict[str, Any]:
        return dict(self._envs)

    def update_env(self, key: str, value: Any) -> None:
        self._envs[key] = value

    def get_metadata(self) -> Dict[str, Any]:
        return dict(self._metadata)

    # ---- serialization --------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self._session_id,
            "created_at": self._created_at,
            "messages": [message.to_dict() for message in self._messages],
            "state": copy.deepcopy(self._state),
            "envs": dict(self._envs),
            "metadata": dict(self._metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Session":
        session = cls(
            session_id=data.get("session_id"),
            envs=data.get("envs"),
            metadata=data.get("metadata"),
        )
        session._created_at = float(data.get("created_at", session._created_at))
        session._state = copy.deepcopy(data.get("state") or {})
        session._messages = [
            Message(**message) for message in data.get("messages", [])
        ]
        return session

    def save(self, path: Union[str, Path]) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Union[str, Path]) -> "Session":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)


class SessionStore:
    """进程内 Session 表，按 session_id 存取。"""

    def __init__(self) -> None:
        self._sessions: Dict[str, Session] = {}

    def create(self, session_id: Optional[str] = None, **kwargs: Any) -> Session:
        session = Session(session_id=session_id, **kwargs)
        self._sessions[session.get_session_id()] = session
        return session

    def get_or_create(self, session_id: Optional[str] = None, **kwargs: Any) -> Session:
        if session_id:
            existing = self._sessions.get(session_id)
            if existing is not None:
                return existing
        return self.create(session_id=session_id, **kwargs)

    def get(self, session_id: str) -> Optional[Session]:
        return self._sessions.get(session_id)

    def remove(self, session_id: str) -> Optional[Session]:
        return self._sessions.pop(session_id, None)

    def clear(self) -> None:
        self._sessions.clear()

    def __len__(self) -> int:
        return len(self._sessions)


def create_agent_session(
        session_id: Optional[str] = None,
        *,
        checkpointer: Optional["Checkpointer"] = None,
        metadata: Optional[Dict[str, Any]] = None,
        **envs: Any,
) -> Session:
    """创建 Agent Session 的快捷函数。"""
    return Session(
        session_id=session_id,
        envs=envs,
        metadata=metadata,
        checkpointer=checkpointer,
    )


# ---- current session (可选，方便工具/日志读取) ------------------------
_current_session: ContextVar[Optional[Session]] = ContextVar(
    "mokoko_current_session", default=None
)


def get_current_session() -> Optional[Session]:
    return _current_session.get()


@contextmanager
def use_session(session: Session) -> Iterator[Session]:
    """在 with 块内把 session 绑定到当前上下文。"""
    token = _current_session.set(session)
    try:
        yield session
    finally:
        _current_session.reset(token)


__all__ = [
    "Session",
    "SessionStore",
    "create_agent_session",
    "get_current_session",
    "use_session",
]
