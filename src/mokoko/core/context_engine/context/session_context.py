# -*- coding: UTF-8 -*-
"""ContextEngine 下的会话上下文。

``SessionModelContext`` 负责：

- 保存一个 session + context_id 下的消息；
- 通过 ContextEngine 构建模型窗口；
- 压缩、状态保存/恢复；
- 窗口变化检测。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Union

from mokoko.core.context_engine.models import (
    ContextStats,
    ContextWindow,
    ContextWindowChange,
)
from mokoko.core.context_engine.processor import ContextProcessor
from mokoko.core.foundation.llm import BaseMessage, Message

if TYPE_CHECKING:
    from mokoko.core.context_engine.engine import ContextEngine
    from mokoko.core.session import Session

MessageLike = Union[BaseMessage, List[BaseMessage]]


class SessionModelContext:
    """一个 session 下的上下文实例。"""

    def __init__(
            self,
            engine: "ContextEngine",
            session: Optional["Session"] = None,
            context_id: str = "default",
            processors: Optional[Sequence[ContextProcessor]] = None,
    ):
        self.engine = engine
        self.session = session
        self._context_id = context_id
        self._messages: List[BaseMessage] = []
        self._processors = list(processors or [])
        self._last_window: Optional[ContextWindow] = None
        self._previous_window: Optional[ContextWindow] = None
        self._last_access_at: Optional[float] = None

    # ---- identity -------------------------------------------------
    def context_id(self) -> str:
        return self._context_id

    def session_id(self) -> str:
        return self.session.get_session_id() if self.session is not None else "default"

    # ---- messages -------------------------------------------------
    def __len__(self) -> int:
        return len(self._messages)

    def __bool__(self) -> bool:
        return True

    def add_messages(self, message: MessageLike) -> List[BaseMessage]:
        if isinstance(message, list):
            self._messages.extend(message)
        else:
            self._messages.append(message)
        return list(self._messages)

    def get_messages(self, size: Optional[int] = None) -> List[BaseMessage]:
        if size is None:
            return list(self._messages)
        if size <= 0:
            return []
        return list(self._messages[-size:])

    def set_messages(self, messages: List[BaseMessage]) -> None:
        self._messages = list(messages)

    def pop_messages(self, size: int = 1) -> List[BaseMessage]:
        size = max(0, int(size))
        if size == 0:
            return []
        removed = self._messages[-size:]
        self._messages = self._messages[:-size]
        return removed

    def clear_messages(self) -> None:
        self._messages.clear()

    # ---- window / compression ------------------------------------
    def get_context_window(
            self,
            system_messages: Optional[Sequence[BaseMessage]] = None,
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> ContextWindow:
        window = self.engine.build_window(
            self._messages,
            tools=tools,
            system_messages=system_messages,
            processors=self._processors,
            context=self,
        )
        self._previous_window = self._last_window
        self._last_window = window
        self._last_access_at = time.time()
        return window

    async def aget_context_window(self, **kwargs: Any) -> ContextWindow:
        return self.get_context_window(**kwargs)

    def compress(self, trigger: Optional[str] = None) -> str:
        """压缩当前消息；返回 compressed / unchanged。"""
        messages, changed = self.engine.compress_messages(self._messages)
        if changed:
            self._messages = messages
            return "compressed"
        return "unchanged"

    # ---- usage / window change -----------------------------------
    def statistic(self) -> ContextStats:
        if self._last_window is not None:
            return self._last_window.statistic
        return self.engine.build_window(self._messages, processors=self._processors).statistic

    def detect_context_window_change(
            self,
            new_window: ContextWindow,
    ) -> Optional[ContextWindowChange]:
        previous = self._previous_window or self._last_window
        if previous is None:
            return None
        old_messages = previous.get_messages()
        new_messages = new_window.get_messages()
        common = 0
        for old, new in zip(old_messages, new_messages):
            if old.model_dump() != new.model_dump():
                break
            common += 1
        changed = not (
            len(old_messages) == len(new_messages) and common == len(new_messages)
        )
        return ContextWindowChange(
            changed=changed,
            previous_message_count=len(old_messages),
            new_message_count=len(new_messages),
            added_messages=max(0, len(new_messages) - common),
            removed_messages=max(0, len(old_messages) - common),
            common_prefix=common,
        )

    # ---- persistence --------------------------------------------
    def save_state(self) -> Dict[str, Any]:
        return {
            "context_id": self._context_id,
            "messages": [message.to_dict() for message in self._messages],
            "last_access_at": self._last_access_at,
        }

    def load_state(self, state: Dict[str, Any]) -> None:
        self._messages = [Message(**message) for message in state.get("messages", [])]
        self._last_access_at = state.get("last_access_at")


__all__ = ["SessionModelContext"]
