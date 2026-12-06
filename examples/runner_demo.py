# -*- coding: UTF-8 -*-
"""L3 演示：Runner 的三个能力（不需要 API key）。

    .venv/bin/python examples/runner_demo.py

1. 同一个 Session 并发调用 -> 被串行化；
2. 不同 Session -> 真并发；
3. 运行中取消 -> stop_reason="cancelled"，工具不执行，历史仍自洽。
"""

import asyncio

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolRegistry, tool
from mokoko.core.runner import AgentRunner
from mokoko.core.single_agent import ReActAgent

CALLS = []


@tool
def write_file(file_path: str) -> str:
    """演示用工具：只记录调用，不真的写文件。

    Args:
        file_path: 目标文件路径。
    """
    CALLS.append(file_path)
    return f"已写入 {file_path}"


class SlowScriptedModel(ScriptedModel):
    """带延迟并统计最大并发的脚本模型。"""

    active = 0
    max_active = 0

    def __init__(self, responses, *, delay=0.05, started=None):
        super().__init__(responses)
        self.delay = delay
        self.started = started

    async def complete(self, messages, tools=None, **kwargs):
        type(self).active += 1
        type(self).max_active = max(type(self).max_active, type(self).active)
        if self.started is not None:
            self.started.set()
        try:
            await asyncio.sleep(self.delay)
            return await super().complete(messages, tools=tools, **kwargs)
        finally:
            type(self).active -= 1


def _reset():
    SlowScriptedModel.active = 0
    SlowScriptedModel.max_active = 0


async def scenario_serial():
    _reset()
    runner = AgentRunner(ReActAgent(
        SlowScriptedModel([AssistantMessage(content="A"), AssistantMessage(content="B")]),
        ToolRegistry(),
    ))
    session = runner.create_session()

    print("[1] 同一个 Session 并发两次 run()")
    results = await asyncio.gather(
        runner.run("第一轮", session=session),
        runner.run("第二轮", session=session),
    )
    print(f"    回答：{[r.answer for r in results]}")
    print(f"    模型最大并发 = {SlowScriptedModel.max_active}（1 表示被串行化）")
    print()


async def scenario_parallel():
    _reset()
    runner = AgentRunner(ReActAgent(
        SlowScriptedModel([AssistantMessage(content="A"), AssistantMessage(content="B")]),
        ToolRegistry(),
    ))

    print("[2] 两个不同 Session 并发")
    await asyncio.gather(
        runner.run("A", session=runner.create_session()),
        runner.run("B", session=runner.create_session()),
    )
    print(f"    模型最大并发 = {SlowScriptedModel.max_active}（2 表示真并发）")
    print()


async def scenario_cancel():
    _reset()
    registry = ToolRegistry()
    registry.register(write_file)
    started = asyncio.Event()
    runner = AgentRunner(ReActAgent(
        SlowScriptedModel([
            AssistantMessage(tool_calls=[ToolCall(
                id="c1", name="write_file", arguments={"file_path": "a.txt"},
            )]),
            AssistantMessage(content="本来还要继续"),
        ], delay=0.1, started=started),
        registry,
    ))
    session = runner.create_session()

    print("[3] 运行中取消")
    task = asyncio.create_task(runner.run("写文件", session=session))
    await started.wait()
    runner.cancel(session.get_session_id(), "用户按了 Ctrl-C")
    result = await task

    print(f"    stop_reason = {result.stop_reason}")
    print(f"    error = {result.error}")
    print(f"    工具执行次数 = {len(CALLS)}")
    print(f"    历史角色 = {[m.role for m in session.get_messages()]}")
    print(f"    最后一条 = {session.get_messages()[-1].content!r}")
    print("    下一轮可以直接继续（历史没有留下未回答的 tool_calls）")


def main():
    asyncio.run(scenario_serial())
    asyncio.run(scenario_parallel())
    asyncio.run(scenario_cancel())


if __name__ == "__main__":
    main()
