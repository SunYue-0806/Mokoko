# -*- coding: UTF-8 -*-
"""Session 多轮、状态和序列化测试。"""

import tempfile
import unittest
from pathlib import Path

from mokoko.core.foundation.llm import (
    AssistantMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from mokoko.core.session import (
    Session,
    SessionStore,
    create_agent_session,
    get_current_session,
    use_session,
)


class TestSession(unittest.TestCase):
    def test_empty_session_is_truthy(self):
        session = Session()
        self.assertEqual(len(session), 0)
        self.assertTrue(session)
        self.assertIs(session or "fallback", session)

    def test_messages(self):
        session = Session()
        session.add_messages(SystemMessage(content="sys"))
        session.add_messages([UserMessage(content="hi"), AssistantMessage(content="hello")])

        self.assertEqual(len(session), 3)
        self.assertEqual([m.role for m in session.get_messages()], ["system", "user", "assistant"])
        self.assertEqual([m.role for m in session.get_messages(size=1)], ["assistant"])

        session.clear_messages()
        self.assertEqual(session.get_messages(), [])

    def test_state_and_envs(self):
        session = Session(envs={"user": "u1"})
        session.update_state({"step": 1})
        session.update_env("tenant", "t1")

        self.assertEqual(session.get_state("step"), 1)
        self.assertEqual(session.get_state(), {"step": 1})
        self.assertEqual(session.get_env("user"), "u1")
        self.assertEqual(session.get_env("tenant"), "t1")
        self.assertEqual(session.get_env("missing", "x"), "x")

    def test_serialization_roundtrip(self):
        session = Session(session_id="s1", envs={"k": "v"}, metadata={"m": 1})
        session.update_state({"step": 2})
        session.add_messages([
            SystemMessage(content="sys"),
            UserMessage(content="hi"),
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="add", arguments='{"a": 1}'),
            ], finish_reason="tool_calls"),
            ToolMessage(content="1", tool_call_id="call_1"),
        ])

        restored = Session.from_dict(session.to_dict())

        self.assertEqual(restored.get_session_id(), "s1")
        self.assertEqual(restored.get_env("k"), "v")
        self.assertEqual(restored.get_state("step"), 2)
        self.assertEqual([m.role for m in restored.get_messages()],
                         ["system", "user", "assistant", "tool"])
        assistant = restored.get_messages()[2]
        self.assertEqual(assistant.tool_calls[0].name, "add")
        self.assertEqual(assistant.finish_reason, "tool_calls")

    def test_save_and_load(self):
        session = create_agent_session("s2", tenant="t")
        session.add_messages(UserMessage(content="hello"))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.json"
            session.save(path)
            loaded = Session.load(path)

        self.assertEqual(loaded.get_session_id(), "s2")
        self.assertEqual(loaded.get_env("tenant"), "t")
        self.assertEqual(loaded.get_messages()[0].content_text(), "hello")

    def test_session_store(self):
        store = SessionStore()
        created = store.get_or_create("s3")
        same = store.get_or_create("s3")
        self.assertIs(created, same)
        self.assertIs(store.get("s3"), created)
        self.assertEqual(len(store), 1)
        self.assertIs(store.remove("s3"), created)
        self.assertIsNone(store.get("s3"))

    def test_current_session(self):
        session = Session()
        self.assertIsNone(get_current_session())
        with use_session(session) as bound:
            self.assertIs(bound, session)
            self.assertIs(get_current_session(), session)
        self.assertIsNone(get_current_session())


if __name__ == "__main__":
    unittest.main()
