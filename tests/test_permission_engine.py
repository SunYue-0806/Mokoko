# -*- coding: UTF-8 -*-
"""PermissionEngine / ToolPermissionHook 测试。"""

import unittest

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolExecutor, ToolRegistry, tool
from mokoko.core.session import Session
from mokoko.core.single_agent import ReActAgent
from mokoko.harness.security.permission import (
    PERMISSION_AUTO_CONFIRM_KEY,
    ApprovalRequest,
    ApprovalResponse,
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from tests.support import FakeTool, run


class TestPermissionEngine(unittest.TestCase):
    def test_default_is_ask(self):
        engine = PermissionEngine()
        result = engine.check("unknown", {})
        self.assertEqual(result.decision, PermissionDecision.ASK)

    def test_rule_allow_and_deny(self):
        engine = PermissionEngine({
            "read_file": PermissionDecision.ALLOW,
            "bash": "deny",
        })
        self.assertTrue(engine.check("read_file", {}).is_allowed)
        self.assertTrue(engine.check("bash", {}).is_denied)

    def test_wildcard_and_callable_rule(self):
        engine = PermissionEngine(
            {"*": PermissionDecision.DENY, "write_file": lambda name, args: PermissionDecision.ALLOW},
            default=PermissionDecision.ASK,
        )
        self.assertTrue(engine.check("write_file", {}).is_allowed)
        self.assertTrue(engine.check("other", {}).is_denied)


class TestToolPermissionHook(unittest.TestCase):
    async def _execute(self, handler, *, session=None, remember=False, calls=None):
        tool = FakeTool("write")
        registry = ToolRegistry()
        registry.register(tool)
        engine = PermissionEngine({"write": PermissionDecision.ASK})
        hook = ToolPermissionHook(engine, handler)
        executor = ToolExecutor(registry, hooks=[hook])
        result = (await executor.execute(
            [{"id": "1", "name": "write", "arguments": {}}],
            session=session,
        ))[0]
        return tool, result

    def test_ask_approved(self):
        requests = []

        async def approve(request: ApprovalRequest):
            requests.append(request)
            return ApprovalResponse(approved=True)

        tool, result = run(self._execute(approve))
        self.assertTrue(result.success)
        self.assertEqual(tool.calls, 1)
        self.assertEqual(requests[0].tool_name, "write")

    def test_ask_rejected(self):
        async def reject(request: ApprovalRequest):
            return ApprovalResponse(approved=False, feedback="用户不同意")

        tool, result = run(self._execute(reject))
        self.assertFalse(result.success)
        self.assertIn("用户不同意", result.content)
        self.assertEqual(tool.calls, 0)

    def test_ask_without_handler_fails_closed(self):
        tool, result = run(self._execute(None))
        self.assertFalse(result.success)
        self.assertIn("没有审批回调", result.content)
        self.assertEqual(tool.calls, 0)

    def test_ask_remember_in_session(self):
        session = Session()
        asks = []

        async def approve(request: ApprovalRequest):
            asks.append(request)
            return ApprovalResponse(approved=True, remember=True)

        tool, first = run(self._execute(approve, session=session))
        tool2, second = run(self._execute(approve, session=session))

        self.assertTrue(first.success)
        self.assertTrue(second.success)
        self.assertEqual(len(asks), 1)
        self.assertEqual(tool.calls, 1)
        self.assertEqual(tool2.calls, 1)
        self.assertTrue(session.get_state(PERMISSION_AUTO_CONFIRM_KEY)["write"])

    def test_agent_passes_session_to_permission_hook(self):
        session = Session()
        asks = []
        executed = []

        async def approve(request: ApprovalRequest):
            asks.append(request)
            return ApprovalResponse(approved=True, remember=True)

        @tool
        def write(value: str) -> str:
            """写入内容。"""
            executed.append(value)
            return f"wrote:{value}"

        registry = ToolRegistry()
        registry.register(write)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="c1", name="write", arguments='{"value":"a"}'),
            ]),
            AssistantMessage(tool_calls=[
                ToolCall(id="c2", name="write", arguments='{"value":"b"}'),
            ]),
            AssistantMessage(content="done"),
        ])
        agent = ReActAgent(
            model,
            registry,
            tool_hooks=[ToolPermissionHook(
                PermissionEngine({"write": PermissionDecision.ASK}),
                approve,
            )],
        )

        result = run(agent.run("写两次", session=session))

        self.assertEqual(result.answer, "done")
        self.assertEqual(len(asks), 1)
        self.assertEqual(executed, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
