# -*- coding: UTF-8 -*-
"""工具权限 Hook 测试。"""

import unittest

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import (
    ToolCall as ExecutorCall,
    ToolExecutor,
    ToolHook,
    ToolRegistry,
)
from mokoko.core.single_agent import ReActAgent
from mokoko.harness.security.permission import PermissionHook
from tests.support import FakeTool, run


class RewriteArgumentsHook(ToolHook):
    async def before_tool_call(self, ctx):
        ctx.arguments["value"] = 42
        return True


class RewriteResultHook(ToolHook):
    async def after_tool_call(self, ctx):
        ctx.result.content = "redacted"


class TestToolHooks(unittest.TestCase):
    def _executor(self, tool, hooks):
        registry = ToolRegistry()
        registry.register(tool)
        return ToolExecutor(registry, hooks=hooks)

    def test_permission_hook_denies_tool(self):
        tool = FakeTool("danger")
        executor = self._executor(tool, [PermissionHook(deny_tools={"danger"})])

        result = run(executor.execute([
            ExecutorCall(id="1", name="danger", arguments={}),
        ]))[0]

        self.assertFalse(result.success)
        self.assertIn("工具调用被拒绝", result.content)
        self.assertEqual(tool.calls, 0)

    def test_permission_hook_allows_tool(self):
        tool = FakeTool("safe")
        executor = self._executor(tool, [PermissionHook(allow_tools={"safe"})])

        result = run(executor.execute([
            ExecutorCall(id="1", name="safe", arguments={}),
        ]))[0]

        self.assertTrue(result.success)
        self.assertEqual(tool.calls, 1)

    def test_before_hook_can_rewrite_arguments(self):
        tool = FakeTool("worker")
        executor = self._executor(tool, [RewriteArgumentsHook()])

        run(executor.execute([
            ExecutorCall(id="1", name="worker", arguments={}),
        ]))

        self.assertEqual(tool.events[0][2], {"value": 42})

    def test_after_hook_can_rewrite_result(self):
        tool = FakeTool("worker")
        executor = self._executor(tool, [RewriteResultHook()])

        result = run(executor.execute([
            ExecutorCall(id="1", name="worker", arguments={}),
        ]))[0]

        self.assertTrue(result.success)
        self.assertEqual(result.content, "redacted")

    def test_agent_tool_permission_denial(self):
        tool = FakeTool("danger")
        registry = ToolRegistry()
        registry.register(tool)
        model = ScriptedModel([
            AssistantMessage(tool_calls=[
                ToolCall(id="call_1", name="danger", arguments="{}"),
            ]),
            lambda messages, tools: AssistantMessage(
                content=f"工具被拒绝：{messages[-1].content_text()}"
            ),
        ])
        agent = ReActAgent(
            model,
            registry,
            tool_hooks=[PermissionHook(deny_tools={"danger"})],
        )

        result = run(agent.run("执行危险工具"))

        self.assertEqual(tool.calls, 0)
        self.assertFalse(result.tool_results[0].success)
        self.assertIn("工具调用被拒绝", result.tool_results[0].content)
        self.assertEqual(result.answer, f"工具被拒绝：{result.tool_results[0].content}")


if __name__ == "__main__":
    unittest.main()
