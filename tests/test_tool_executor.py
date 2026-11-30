# -*- coding: UTF-8 -*-
"""ToolExecutor 调度、超时、重试和参数解析测试。"""

import time
import unittest

from mokoko.core.foundation.tool import (
    ToolCall,
    ToolExecutor,
    ToolRegistry,
)
from tests.support import FakeTool, run


class TestToolExecutor(unittest.IsolatedAsyncioTestCase):
    async def test_result_order_and_unknown_tool(self):
        registry = ToolRegistry()
        a = FakeTool("a")
        b = FakeTool("b")
        registry.register_all(a, b)
        executor = ToolExecutor(registry)

        results = await executor.execute([
            ToolCall("1", "a"),
            ToolCall("2", "nope"),
            ToolCall("3", "b"),
        ])

        self.assertEqual([r.call_id for r in results], ["1", "2", "3"])
        self.assertTrue(results[0].success)
        self.assertFalse(results[1].success)
        self.assertIn("工具不存在", results[1].error)
        self.assertTrue(results[2].success)

    async def test_parallel_safe_overlap(self):
        registry = ToolRegistry()
        registry.register_all(
            FakeTool("a", delay=0.2),
            FakeTool("b", delay=0.2),
        )
        started = time.monotonic()
        results = await ToolExecutor(registry).execute([ToolCall("1", "a"), ToolCall("2", "b")])
        elapsed = time.monotonic() - started

        self.assertTrue(all(r.success for r in results))
        self.assertLess(elapsed, 0.35)

    async def test_non_parallel_barrier(self):
        registry = ToolRegistry()
        a = FakeTool("a", delay=0.12, parallel_safe=True)
        b = FakeTool("b", delay=0.05, parallel_safe=False)
        c = FakeTool("c", delay=0.12, parallel_safe=True)
        registry.register_all(a, b, c)

        await ToolExecutor(registry).execute([
            ToolCall("1", "a"), ToolCall("2", "b"), ToolCall("3", "c"),
        ])

        self.assertGreaterEqual(b.events[0][1], a.events[-1][1] - 0.01)
        self.assertGreaterEqual(c.events[0][1], b.events[-1][1] - 0.01)

    async def test_same_file_lane_is_serial(self):
        registry = ToolRegistry()
        read = FakeTool("read_file", delay=0.12, parallel_safe=True)
        write = FakeTool("write_file", delay=0.01, parallel_safe=True)
        registry.register_all(read, write)

        await ToolExecutor(registry).execute([
            ToolCall("1", "read_file", {"file_path": "a.txt"}),
            ToolCall("2", "write_file", {"file_path": "a.txt", "content": "x"}),
        ])

        self.assertLessEqual(read.events[-1][1], write.events[0][1] + 0.005)

    async def test_timeout(self):
        registry = ToolRegistry()
        registry.register(FakeTool(
            "slow", delay=0.3, timeout=0.05,
            idempotent=False, parallel_safe=False,
        ))
        result = (await ToolExecutor(registry, default_timeout=10).execute([
            ToolCall("1", "slow"),
        ]))[0]

        self.assertFalse(result.success)
        self.assertIn("超时", result.error)
        self.assertEqual(result.attempts, 1)

    async def test_idempotent_retry_on_retryable_exception(self):
        registry = ToolRegistry()
        registry.register(FakeTool(
            "flaky", fail_times=1, exc_type=ConnectionResetError,
            idempotent=True, parallel_safe=False,
        ))
        result = (await ToolExecutor(registry, max_retries=1).execute([
            ToolCall("1", "flaky"),
        ]))[0]

        self.assertTrue(result.success)
        self.assertEqual(result.attempts, 2)

    async def test_value_error_not_retried(self):
        registry = ToolRegistry()
        registry.register(FakeTool(
            "bad", fail_times=1, exc_type=ValueError,
            idempotent=True, parallel_safe=False,
        ))
        result = (await ToolExecutor(registry, max_retries=1).execute([
            ToolCall("1", "bad"),
        ]))[0]

        self.assertFalse(result.success)
        self.assertEqual(result.attempts, 1)

    async def test_business_failure_not_retried(self):
        registry = ToolRegistry()
        tool = FakeTool("biz", fail_output=True, idempotent=True)
        registry.register(tool)
        result = (await ToolExecutor(registry, max_retries=2).execute([
            ToolCall("1", "biz"),
        ]))[0]

        self.assertFalse(result.success)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(tool.calls, 1)

    async def test_card_properties_timeout(self):
        registry = ToolRegistry()
        registry.register(FakeTool(
            "slow",
            delay=0.3,
            idempotent=False,
            properties={"resilience": {"timeout_s": 0.05}},
        ))
        result = (await ToolExecutor(registry, default_timeout=10).execute([
            ToolCall("1", "slow"),
        ]))[0]

        self.assertFalse(result.success)
        self.assertIn("超时", result.error)

    async def test_json_argument_repair(self):
        registry = ToolRegistry()
        echo = FakeTool("echo")
        registry.register(echo)
        executor = ToolExecutor(registry)

        result = (await executor.execute([
            {"id": "1", "name": "echo", "arguments": '{"x": 1'},
        ]))[0]
        self.assertTrue(result.success)
        self.assertEqual(echo.events[-1][2], {"x": 1})

        calls_before = echo.calls
        result = (await executor.execute([
            {"id": "2", "name": "echo", "arguments": "not json"},
        ]))[0]
        self.assertFalse(result.success)
        self.assertIn("参数解析失败", result.error)
        self.assertEqual(echo.calls, calls_before)

    async def test_to_message(self):
        registry = ToolRegistry()
        registry.register(FakeTool("a"))
        result = (await ToolExecutor(registry).execute([ToolCall("1", "a")]))[0]

        self.assertEqual(result.to_message(), {
            "role": "tool",
            "tool_call_id": "1",
            "content": result.content,
        })


if __name__ == "__main__":
    unittest.main()
