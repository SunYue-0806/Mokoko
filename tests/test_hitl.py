# -*- coding: UTF-8 -*-
"""L1.4：remember、CLI 审批模式、跨进程恢复。"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mokoko import cli
from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel
from mokoko.core.foundation.llm import ToolCall as LLMToolCall
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.session import Session
from mokoko.core.single_agent import InterruptAnswer, ReActAgent
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from tests.support import FakeTool, run

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _write_call(call_id, file_path):
    return AssistantMessage(tool_calls=[LLMToolCall(
        id=call_id, name="write_file", arguments={"file_path": file_path},
    )])


class TestRemember(unittest.TestCase):
    def test_remember_skips_future_approval(self):
        tool = FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        agent = ReActAgent(
            ScriptedModel([
                _write_call("c1", "a.txt"),
                AssistantMessage(content="写好了"),
                _write_call("c2", "b.txt"),
                AssistantMessage(content="又写好了"),
            ]),
            registry,
            tool_hooks=[ToolPermissionHook(
                PermissionEngine({"write_file": PermissionDecision.ASK}),
                interrupt_on_ask=True,
            )],
        )
        session = Session()

        first = run(agent.run("写 a", session=session))
        self.assertEqual(first.stop_reason, "interrupted")

        run(agent.resume(session, [InterruptAnswer(
            tool_call_id="c1", approved=True, remember=True,
        )]))
        self.assertEqual(session.get_state("permission_auto_confirm"), {"write_file": True})
        self.assertEqual(tool.calls, 1)

        # 第二次同名工具：不该再中断，直接执行。
        second = run(agent.run("写 b", session=session))
        self.assertEqual(second.stop_reason, "final")
        self.assertEqual(tool.calls, 2)


class TestCliApproval(unittest.TestCase):
    SETTINGS = {"api_key": "sk-test", "base_url": "https://example/v1", "model": "m"}
    REQUEST = {
        "tool_call_id": "c1",
        "tool_name": "write_file",
        "arguments": {"file_path": "a.txt"},
        "reason": "需要确认",
    }

    def test_yes_and_always(self):
        with mock.patch("builtins.input", return_value="a"), contextlib.redirect_stdout(io.StringIO()):
            answers = run(cli._ask_approvals([self.REQUEST]))

        self.assertEqual(len(answers), 1)
        self.assertTrue(answers[0].approved)
        self.assertTrue(answers[0].remember)
        self.assertEqual(answers[0].tool_call_id, "c1")

    def test_no_denies(self):
        with mock.patch("builtins.input", return_value="n"), contextlib.redirect_stdout(io.StringIO()):
            answers = run(cli._ask_approvals([self.REQUEST]))

        self.assertFalse(answers[0].approved)

    def test_invalid_then_retry(self):
        with mock.patch("builtins.input", side_effect=["x", "y"]), contextlib.redirect_stdout(io.StringIO()):
            answers = run(cli._ask_approvals([self.REQUEST]))

        self.assertTrue(answers[0].approved)

    def test_hitl_implies_write_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = cli.build_agent(self.SETTINGS, Path(tmp), hitl=True)

        names = {tool.card.name for tool in agent.tool_registry.list()}
        self.assertTrue({"write_file", "edit_file", "bash"} <= names)

    def test_hitl_agent_wires_ask_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = cli.build_agent(
                self.SETTINGS, Path(tmp), allow_write=True, hitl=True,
            )

        hooks = agent.tool_executor.hooks
        self.assertEqual(len(hooks), 1)
        self.assertIsInstance(hooks[0], ToolPermissionHook)
        self.assertTrue(hooks[0].interrupt_on_ask)
        engine = hooks[0].engine
        self.assertEqual(engine.check("write_file").decision, PermissionDecision.ASK)
        self.assertEqual(engine.check("bash").decision, PermissionDecision.ASK)
        self.assertEqual(engine.check("read_file").decision, PermissionDecision.ALLOW)


class TestDemoMode(unittest.TestCase):
    def _run_demo(self, workspace, choice):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("builtins.input", return_value=choice), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["--demo", "--workspace", workspace])
        return out.getvalue()

    def test_demo_approve_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = self._run_demo(tmp, "y")

            self.assertIn("stop_reason=final", output)
            self.assertIn("[审批]", output)
            self.assertEqual(
                (Path(tmp) / cli.DEMO_FILE).read_text(encoding="utf-8"),
                "hello from demo",
            )

    def test_demo_deny_skips_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = self._run_demo(tmp, "n")

            self.assertIn("没有写文件", output)
            self.assertFalse((Path(tmp) / cli.DEMO_FILE).exists())


class TestCrossProcessResume(unittest.TestCase):
    def test_pause_then_resume_in_another_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "ws"

            pause = subprocess.run(
                [sys.executable, "examples/resume_demo.py", "--workspace", str(workspace)],
                cwd=PROJECT_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(pause.returncode, 0, pause.stderr)
            self.assertIn("等到确认", pause.stdout)
            self.assertIn("现场已落盘", pause.stdout)
            self.assertFalse((workspace / "hello.txt").exists())

            resumed = subprocess.run(
                [sys.executable, "examples/resume_demo.py",
                 "--workspace", str(workspace), "--resume", "--remember"],
                cwd=PROJECT_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertIn("stop_reason = final", resumed.stdout)
            self.assertEqual(
                (workspace / "hello.txt").read_text(encoding="utf-8"),
                "hello",
            )
            self.assertIn('"write_file": true', resumed.stdout)


if __name__ == "__main__":
    unittest.main()
