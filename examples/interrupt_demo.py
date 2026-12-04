# -*- coding: UTF-8 -*-
"""L1 演示：中断（停下来）→ 恢复（继续跑）。

不需要 API key：用 ScriptedModel 模拟模型发起一次 write_file 调用。

运行：

    .venv/bin/python examples/interrupt_demo.py

四段输出：

1. 旧行为（interrupt_on_ask=False）：ASK 没有审批回调 -> 失败的工具结果；
2. 中断：run() 返回 interrupted，现场进 session.state；
3. 批准恢复：resume() 真的执行工具，循环继续到最终回答；
4. 拒绝恢复：工具不执行，feedback 作为 ToolMessage 回给模型。
"""

import asyncio
import json
import tempfile
from pathlib import Path

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.session import InMemoryCheckpointer, Session
from mokoko.core.single_agent import (
    INTERRUPTION_KEY,
    InterruptAnswer,
    ReActAgent,
)
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from mokoko.harness.tools import create_write_tools

PROMPT = "把 hello 写到 hello.txt"


def _scripted_model():
    call = ToolCall(
        id="call_1",
        name="write_file",
        arguments={"file_path": "hello.txt", "content": "hello"},
    )
    return ScriptedModel([
        AssistantMessage(tool_calls=[call]),
        AssistantMessage(content="写好了"),
    ])


def _agent(base_dir, *, interrupt_on_ask):
    registry = ToolRegistry()
    registry.register_all(*create_write_tools(base_dir=base_dir))
    hook = ToolPermissionHook(
        PermissionEngine({"write_file": PermissionDecision.ASK}),
        interrupt_on_ask=interrupt_on_ask,
    )
    return ReActAgent(_scripted_model(), registry, tool_hooks=[hook])


def _dump_messages(session):
    for message in session.get_messages():
        suffix = ""
        if getattr(message, "tool_calls", None):
            suffix = f" tool_calls={[call.name for call in message.tool_calls]}"
        print(f"    {message.role}{suffix}: {message.content!r}")


def scenario_deny(base_dir):
    agent = _agent(base_dir, interrupt_on_ask=False)
    session = Session()

    result = asyncio.run(agent.run(PROMPT, session=session))
    tool_result = result.tool_results[0]
    print("[1] interrupt_on_ask=False（旧行为）：不中断")
    print(f"  stop_reason = {result.stop_reason}")
    print(f"  tool_result.content = {tool_result.content}")
    print(f"  hello.txt 存在吗：{(base_dir / 'hello.txt').exists()}")
    print()


def scenario_interrupt(base_dir):
    checkpointer = InMemoryCheckpointer()
    agent = _agent(base_dir, interrupt_on_ask=True)
    session = Session(session_id="demo-session")
    session.attach_checkpointer(checkpointer)

    result = asyncio.run(agent.run(PROMPT, session=session))
    state = result.interrupt

    print("[2] interrupt_on_ask=True：中断并记住现场")
    print(f"  stop_reason = {result.stop_reason}   steps = {result.steps}")
    print(f"  interrupt.iteration = {state.iteration}")
    for request in state.requests:
        print(f"  等确认：{request.tool_name}({request.arguments}) "
              f"id={request.tool_call_id}")
    print(f"  hello.txt 存在吗：{(base_dir / 'hello.txt').exists()}")
    print("  Session 消息（最后一条没有对应的 tool 消息）：")
    _dump_messages(session)
    persisted = session.get_state(INTERRUPTION_KEY)
    print("  session.state 里存下的现场：")
    print("   ", json.dumps(persisted, ensure_ascii=False)[:150] + " ...")
    print(f"  从 checkpoint 读回来：iteration = "
          f"{checkpointer.load('demo-session').get_state(INTERRUPTION_KEY)['iteration']}")

    print("  没恢复就再跑一次：")
    try:
        asyncio.run(agent.run("再写一次", session=session))
    except RuntimeError as exc:
        print(f"    RuntimeError: {exc}")
    print()


def scenario_resume_approve(base_dir):
    agent = _agent(base_dir, interrupt_on_ask=True)
    session = Session()
    first = asyncio.run(agent.run(PROMPT, session=session))

    print("[3] resume(批准)：真正执行工具，然后继续跑")
    result = asyncio.run(agent.resume(session, [InterruptAnswer(
        tool_call_id=first.interrupt.requests[0].tool_call_id,
        approved=True,
    )]))

    print(f"  stop_reason = {result.stop_reason}   steps = {result.steps}")
    print(f"  answer = {result.answer!r}")
    print(f"  tool_result = {[(r.name, r.success) for r in result.tool_results]}")
    target = base_dir / "hello.txt"
    if target.exists():
        print(f"  hello.txt 内容：{target.read_text(encoding='utf-8')!r}")
    print(f"  state 里还有中断吗：{bool(session.get_state(INTERRUPTION_KEY))}")
    print("  Session 消息：")
    _dump_messages(session)
    print()


def scenario_resume_deny(base_dir):
    agent = _agent(base_dir, interrupt_on_ask=True)
    session = Session()

    first = asyncio.run(agent.run(PROMPT, session=session))
    request = first.interrupt.requests[0]
    print("[4] resume(拒绝)：工具不执行，feedback 回给模型")
    result = asyncio.run(agent.resume(session, [InterruptAnswer(
        tool_call_id=request.tool_call_id,
        approved=False,
        feedback="用户不同意写这个文件",
    )]))

    print(f"  stop_reason = {result.stop_reason}   answer = {result.answer!r}")
    print(f"  hello.txt 存在吗：{(base_dir / 'hello.txt').exists()}")
    tool_messages = [m for m in result.messages if m.role == "tool"]
    print(f"  回给模型的 tool 消息：{tool_messages[0].content!r}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("deny", "interrupt", "approve", "reject"):
            (root / name).mkdir()

        scenario_deny(root / "deny")
        scenario_interrupt(root / "interrupt")
        scenario_resume_approve(root / "approve")
        scenario_resume_deny(root / "reject")


if __name__ == "__main__":
    main()
