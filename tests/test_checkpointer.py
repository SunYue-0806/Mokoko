# -*- coding: UTF-8 -*-
"""Session checkpointer 与 Agent 持久化测试。"""

import tempfile
import unittest
from pathlib import Path

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.session import (
    InMemoryCheckpointer,
    JsonFileCheckpointer,
    Session,
    create_agent_session,
)
from mokoko.core.session.checkpointer import NoopCheckpointer
from mokoko.core.single_agent import ReActAgent


class TestCheckpointer(unittest.TestCase):
    def test_in_memory_checkpointer(self):
        checkpointer = InMemoryCheckpointer()
        session = Session(session_id="s1")
        session.add_messages(AssistantMessage(content="hello"))

        checkpointer.save(session)
        self.assertTrue(checkpointer.exists("s1"))
        loaded = checkpointer.load("s1")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.get_session_id(), "s1")
        self.assertEqual(loaded.get_messages()[0].content_text(), "hello")
        self.assertTrue(loaded.has_checkpointer())

        self.assertTrue(checkpointer.delete("s1"))
        self.assertFalse(checkpointer.exists("s1"))
        self.assertIsNone(checkpointer.load("s1"))

    def test_json_file_checkpointer(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpointer = JsonFileCheckpointer(directory)
            session = create_agent_session("s2", checkpointer=checkpointer, tenant="t")
            session.update_state({"step": 1})
            session.add_messages(AssistantMessage(content="hello"))
            session.commit()

            self.assertTrue(checkpointer.exists("s2"))
            loaded = checkpointer.load("s2")
            self.assertEqual(loaded.get_env("tenant"), "t")
            self.assertEqual(loaded.get_state("step"), 1)
            self.assertEqual(loaded.get_messages()[0].content_text(), "hello")

            self.assertTrue(checkpointer.delete("s2"))
            self.assertFalse((Path(directory) / "s2.json").exists())

    def test_noop_checkpointer(self):
        checkpointer = NoopCheckpointer()
        session = Session()
        checkpointer.save(session)
        self.assertFalse(checkpointer.exists(session.get_session_id()))
        self.assertIsNone(checkpointer.load(session.get_session_id()))
        self.assertFalse(checkpointer.delete(session.get_session_id()))


class TestAgentCheckpointing(unittest.IsolatedAsyncioTestCase):
    async def test_agent_auto_session_is_committed(self):
        checkpointer = InMemoryCheckpointer()
        agent = ReActAgent(
            ScriptedModel([AssistantMessage(content="hello")]),
            ToolRegistry(),
            checkpointer=checkpointer,
        )

        result = await agent.run("hi")

        self.assertTrue(checkpointer.exists(result.session_id))
        loaded = checkpointer.load(result.session_id)
        self.assertEqual([m.role for m in loaded.get_messages()], ["system", "user", "assistant"])

    async def test_continue_from_checkpoint(self):
        checkpointer = InMemoryCheckpointer()
        first_agent = ReActAgent(
            ScriptedModel([AssistantMessage(content="first")]),
            ToolRegistry(),
            checkpointer=checkpointer,
        )
        first = await first_agent.run("A")

        session = checkpointer.load(first.session_id)
        self.assertIsNotNone(session)

        second_agent = ReActAgent(
            ScriptedModel([AssistantMessage(content="second")]),
            ToolRegistry(),
            checkpointer=checkpointer,
        )
        second = await second_agent.run("B", session=session)

        self.assertEqual(second.answer, "second")
        self.assertEqual([m.role for m in session.get_messages()],
                         ["system", "user", "assistant", "user", "assistant"])
        self.assertEqual(session.get_messages()[-1].content_text(), "second")


if __name__ == "__main__":
    unittest.main()
