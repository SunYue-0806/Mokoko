# -*- coding: UTF-8 -*-
"""L2：用量聚合、run_id、trace 落盘。"""

import json
import tempfile
import unittest
from pathlib import Path

from mokoko.core.foundation.llm import (
    AssistantMessage,
    ScriptedModel,
    UsageMetadata,
)
from mokoko.core.foundation.llm import ToolCall as LLMToolCall
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.session import Session
from mokoko.core.single_agent import (
    AgentStreamEvent,
    InterruptAnswer,
    InterruptionState,
    ReActAgent,
)
from mokoko.core.single_agent.trace import JsonlTraceWriter, event_category
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from tests.support import FakeTool, run


def _writer_call(call_id="c1"):
    return AssistantMessage(
        tool_calls=[LLMToolCall(
            id=call_id, name="write_file", arguments={"file_path": "a.txt"},
        )],
        usage_metadata=UsageMetadata(input_tokens=10, output_tokens=5, total_tokens=15),
    )


class TestUsage(unittest.TestCase):
    def _agent(self, responses, tool=None):
        tool = tool or FakeTool("write_file")
        registry = ToolRegistry()
        registry.register(tool)
        return ReActAgent(ScriptedModel(responses), registry), tool

    def test_aggregates_tokens_across_steps(self):
        agent, _ = self._agent([
            _writer_call(),
            AssistantMessage(
                content="done",
                usage_metadata=UsageMetadata(input_tokens=20, output_tokens=7),
            ),
        ])

        result = run(agent.run("写文件"))

        usage = result.usage
        self.assertEqual(usage.prompt_tokens, 30)
        self.assertEqual(usage.completion_tokens, 12)
        self.assertEqual(usage.total_tokens, 42)   # 第二次没给 total，按 20+7 补
        self.assertEqual(usage.llm_calls, 2)
        self.assertEqual(usage.tool_calls, 1)
        self.assertEqual(usage.steps, 2)
        self.assertGreater(usage.elapsed_seconds, 0.0)
        self.assertEqual(usage.run_id, result.run_id)

    def test_counts_tool_failures(self):
        tool = FakeTool("write_file", fail_output=True)
        agent, _ = self._agent([
            _writer_call(),
            AssistantMessage(content="工具失败了", usage_metadata=UsageMetadata()),
        ], tool=tool)

        usage = run(agent.run("写文件")).usage

        self.assertEqual(usage.tool_calls, 1)
        self.assertEqual(usage.failed_tool_calls, 1)
        self.assertEqual(usage.tool_failure_rate, 1.0)

    def test_result_to_dict_contains_usage(self):
        agent, _ = self._agent([AssistantMessage(content="hi", usage_metadata=UsageMetadata(
            input_tokens=3, output_tokens=4, total_tokens=7,
        ))])

        payload = run(agent.run("hi")).to_dict()

        self.assertEqual(payload["usage"]["total_tokens"], 7)
        self.assertTrue(payload["run_id"])

    def test_run_id_survives_interrupt_and_resume(self):
        registry = ToolRegistry()
        registry.register(FakeTool("write_file"))
        agent = ReActAgent(
            ScriptedModel([
                _writer_call(),
                AssistantMessage(content="写好了", usage_metadata=UsageMetadata(
                    input_tokens=5, output_tokens=2, total_tokens=7,
                )),
            ]),
            registry,
            tool_hooks=[ToolPermissionHook(
                PermissionEngine({"write_file": PermissionDecision.ASK}),
                interrupt_on_ask=True,
            )],
        )
        session = Session()

        first = run(agent.run("写文件", session=session, run_id="run-fixed"))
        self.assertEqual(first.run_id, "run-fixed")
        state = InterruptionState.from_dict(session.get_state("__react_agent_interruption__"))
        self.assertEqual(state.run_id, "run-fixed")

        resumed = run(agent.resume(session, [InterruptAnswer(
            tool_call_id="c1", approved=True,
        )]))

        self.assertEqual(resumed.run_id, "run-fixed")  # 跨阶段沿用同一个 run_id
        self.assertEqual(resumed.usage.llm_calls, 1)


class TestTraceWriter(unittest.TestCase):
    def test_categories(self):
        self.assertEqual(event_category("llm.delta"), "output")
        self.assertEqual(event_category("final"), "output")
        self.assertEqual(event_category("tool.start"), "trace")
        self.assertEqual(event_category("llm.reasoning"), "trace")

    def test_writes_jsonl_with_run_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"
            with JsonlTraceWriter(path, run_id="r1") as writer:
                writer.write(AgentStreamEvent(type="llm.delta", index=1,
                                              payload={"content": "hi"}))
                writer.write(AgentStreamEvent(type="tool.start", index=1,
                                              payload={"name": "read_file"}))
                writer.write(AgentStreamEvent(type="final", index=1,
                                              payload={"answer": "hi"}))
                writer.write_record("resume.result", {"stop_reason": "final"})

            lines = [json.loads(line) for line in path.read_text().splitlines()]

        self.assertEqual(len(lines), 4)
        self.assertEqual(
            [line["category"] for line in lines],
            ["output", "trace", "output", "output"],
        )
        self.assertTrue(all(line["run_id"] == "r1" for line in lines))
        self.assertTrue(all("ts" in line for line in lines))
        self.assertEqual(lines[1]["payload"]["name"], "read_file")

    def test_appends_to_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"
            for run_id in ("a", "b"):
                with JsonlTraceWriter(path, run_id=run_id) as writer:
                    writer.write(AgentStreamEvent(type="final", payload={}))

            run_ids = [json.loads(line)["run_id"] for line in path.read_text().splitlines()]

        self.assertEqual(run_ids, ["a", "b"])


class TestStreamObservability(unittest.TestCase):
    def test_final_event_carries_usage_and_run_id(self):
        registry = ToolRegistry()
        registry.register(FakeTool("write_file"))
        agent = ReActAgent(ScriptedModel([AssistantMessage(
            content="hi",
            usage_metadata=UsageMetadata(input_tokens=1, output_tokens=2, total_tokens=3),
        )]), registry)

        async def collect():
            return [event async for event in agent.stream("hi", run_id="r-stream")]

        events = run(collect())
        final = events[-1]
        self.assertEqual(final.type, "final")
        self.assertEqual(final.payload["run_id"], "r-stream")
        self.assertEqual(final.payload["usage"]["total_tokens"], 3)

    def test_cli_trace_flag_default_path(self):
        from mokoko import cli

        self.assertEqual(cli.parse_args(["--trace"]).trace, ".mokoko/trace.jsonl")
        self.assertEqual(cli.parse_args(["--trace", "/tmp/t.jsonl"]).trace, "/tmp/t.jsonl")
        self.assertIsNone(cli.parse_args([]).trace)


if __name__ == "__main__":
    unittest.main()
