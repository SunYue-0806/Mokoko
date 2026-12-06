# -*- coding: UTF-8 -*-
"""Runner：把「建会话 → 跑 Agent → 落盘」收成一个对象。

它不产生新的 Agent 能力，解决的是**使用侧**的三个问题：

1. **会话怎么来**：`create_session()` / `load_session()`，统一绑定 checkpointer；
2. **同一个会话被并发调用**：每会话一把 ``asyncio.Lock``，默认串行；
3. **跑一半要能停**：`cancel(session_id)` 翻取消标志，Agent 在安全点收尾。

agent-core 的 `core/runner/runner.py` 还负责资源管理、workflow/team 的编排
和流式输出分流；这里只保留单 Agent 需要的最小语义。
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Dict, List, Optional, Set

from mokoko.core.session import Checkpointer, Session, create_agent_session
from mokoko.core.single_agent.control import RunControl
from mokoko.core.single_agent.models import AgentResult, AgentStreamEvent


class SessionBusyError(RuntimeError):
    """同一个 Session 已有运行在进行（``wait=False`` 时抛出）。"""

    def __init__(self, session_id: str):
        self.session_id = session_id
        super().__init__(f"Session {session_id} 正在运行中，请稍后再试")


class AgentRunner:
    """单 Agent 的会话与运行管理。"""

    def __init__(
            self,
            agent: Any,
            *,
            checkpointer: Optional[Checkpointer] = None,
    ):
        self.agent = agent
        self.checkpointer = (
            checkpointer if checkpointer is not None else getattr(agent, "checkpointer", None)
        )
        self._locks: Dict[str, asyncio.Lock] = {}
        self._controls: Dict[str, RunControl] = {}
        self._sessions: Dict[str, Session] = {}

    # ---- 会话 ---------------------------------------------------
    def create_session(self, session_id: Optional[str] = None) -> Session:
        session = create_agent_session(
            session_id=session_id,
            checkpointer=self.checkpointer,
        )
        self._sessions[session.get_session_id()] = session
        return session

    def load_session(self, session_id: str) -> Optional[Session]:
        """优先取内存里的，其次从 checkpointer 恢复。"""
        if session_id in self._sessions:
            return self._sessions[session_id]
        if self.checkpointer is None:
            return None
        session = self.checkpointer.load(session_id)
        if session is not None:
            self._sessions[session_id] = session
        return session

    def close(self) -> None:
        self._sessions.clear()
        self._controls.clear()
        self._locks.clear()

    # ---- 运行状态 -----------------------------------------------
    @property
    def busy_sessions(self) -> Set[str]:
        return {sid for sid, lock in self._locks.items() if lock.locked()}

    def cancel(self, session_id: str, reason: str = "用户取消") -> bool:
        """请求取消该会话上正在进行的运行；没有在跑就返回 False。"""
        control = self._controls.get(session_id)
        if control is None:
            return False
        control.cancel(reason)
        return True

    def _lock(self, session_id: str) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    def _resolve_session(self, session: Optional[Session]) -> Session:
        if session is not None:
            self._sessions.setdefault(session.get_session_id(), session)
            return session
        return self.create_session()

    async def run(
            self,
            user_input: str,
            session: Optional[Session] = None,
            *,
            run_id: Optional[str] = None,
            wait: bool = True,
            control: Optional[RunControl] = None,
    ) -> AgentResult:
        session = self._resolve_session(session)
        session_id = session.get_session_id()
        lock = self._lock(session_id)
        if not wait and lock.locked():
            raise SessionBusyError(session_id)

        async with lock:
            control = control or RunControl()
            self._controls[session_id] = control
            try:
                return await self.agent.run(
                    user_input, session=session, run_id=run_id, control=control,
                )
            finally:
                self._controls.pop(session_id, None)

    async def resume(
            self,
            session: Optional[Session],
            answers: Any,
            *,
            run_id: Optional[str] = None,
            wait: bool = True,
            control: Optional[RunControl] = None,
    ) -> AgentResult:
        if session is None:
            raise ValueError("resume() 需要传入被中断的 Session")
        session_id = session.get_session_id()
        lock = self._lock(session_id)
        if not wait and lock.locked():
            raise SessionBusyError(session_id)

        async with lock:
            control = control or RunControl()
            self._controls[session_id] = control
            try:
                return await self.agent.resume(
                    session, answers, run_id=run_id, control=control,
                )
            finally:
                self._controls.pop(session_id, None)

    async def stream(
            self,
            user_input: str,
            session: Optional[Session] = None,
            *,
            run_id: Optional[str] = None,
            wait: bool = True,
            control: Optional[RunControl] = None,
    ) -> AsyncIterator[AgentStreamEvent]:
        session = self._resolve_session(session)
        session_id = session.get_session_id()
        session_lock = self._lock(session_id)
        if not wait and session_lock.locked():
            raise SessionBusyError(session_id)

        async with session_lock:
            control = control or RunControl()
            self._controls[session_id] = control
            try:
                async for event in self.agent.stream(
                        user_input, session=session, run_id=run_id, control=control,
                ):
                    yield event
            finally:
                self._controls.pop(session_id, None)


__all__ = ["AgentRunner", "SessionBusyError"]
