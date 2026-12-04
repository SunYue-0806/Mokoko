# -*- coding: UTF-8 -*-
"""L1.4 跨进程恢复 demo：一个进程暂停，另一个进程继续。

第一次（暂停并退出，进程结束）：

    .venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo

第二次（**新的进程**里恢复）：

    .venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo --resume
    .venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo --resume --deny
    .venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo --resume --remember

现场存在 ``<workspace>/.sessions/hitl-demo.json``，用的是 ``JsonFileCheckpointer``，
所以第一次的进程退出后状态不会丢——这就是"可恢复"和"重跑一遍"的区别。
"""

import argparse
import asyncio
import json
from pathlib import Path

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.session import JsonFileCheckpointer, Session
from mokoko.core.single_agent import (
    INTERRUPTION_KEY,
    InterruptAnswer,
    InterruptionState,
    ReActAgent,
)
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    ToolPermissionHook,
)
from mokoko.harness.tools import create_write_tools

SESSION_ID = "hitl-demo"
PROMPT = "把 hello 写到 hello.txt"


def _build_agent(workspace: Path, responses):
    registry = ToolRegistry()
    registry.register_all(*create_write_tools(base_dir=workspace))
    hook = ToolPermissionHook(
        PermissionEngine({
            "write_file": PermissionDecision.ASK,
            "edit_file": PermissionDecision.ASK,
        }),
        interrupt_on_ask=True,
    )
    return ReActAgent(ScriptedModel(responses), registry, tool_hooks=[hook])


def _checkpointer(workspace: Path) -> JsonFileCheckpointer:
    return JsonFileCheckpointer(workspace / ".sessions")


def pause(workspace: Path) -> int:
    call = ToolCall(
        id="call_1",
        name="write_file",
        arguments={"file_path": "hello.txt", "content": "hello"},
    )
    agent = _build_agent(workspace, [
        AssistantMessage(tool_calls=[call]),
        AssistantMessage(content="写好了"),
    ])
    session = Session(session_id=SESSION_ID)
    session.attach_checkpointer(_checkpointer(workspace))

    result = asyncio.run(agent.run(PROMPT, session=session))
    if result.stop_reason != "interrupted":
        print(f"预期 interrupted，实际 {result.stop_reason}")
        return 1

    print(f"[pause] session_id = {SESSION_ID}")
    for request in result.interrupt.requests:
        print(f"  等到确认：{request.tool_name}({request.arguments})")
    print(f"  hello.txt 存在吗：{(workspace / 'hello.txt').exists()}")
    path = workspace / ".sessions" / f"{SESSION_ID}.json"
    print(f"  现场已落盘：{path}（{path.stat().st_size} 字节）")
    print()
    print("这个进程现在退出了。恢复请另开一个进程：")
    print(f"  .venv/bin/python examples/resume_demo.py --workspace {workspace} --resume")
    return 0


def resume(workspace: Path, *, approve: bool, remember: bool) -> int:
    checkpointer = _checkpointer(workspace)
    session = checkpointer.load(SESSION_ID)
    if session is None:
        print(f"找不到会话 {SESSION_ID}，请先不带 --resume 跑一次。")
        return 1

    raw_state = session.get_state(INTERRUPTION_KEY)
    if not raw_state:
        print("这个会话里没有待恢复的中断。")
        return 1

    state = InterruptionState.from_dict(raw_state)
    print(f"[resume] 从快照恢复：停在第 {state.iteration} 步，"
          f"原始输入 {state.original_query!r}")
    for request in state.requests:
        print(f"  待确认：{request.tool_name}({request.arguments})")

    answers = [
        InterruptAnswer(
            tool_call_id=request.tool_call_id,
            approved=approve,
            feedback="" if approve else "用户拒绝执行",
            remember=remember,
        )
        for request in state.requests
    ]

    # 恢复阶段模型只需要给出最终回答（工具调用来自快照）。
    agent = _build_agent(workspace, [AssistantMessage(content="写好了")])
    result = asyncio.run(agent.resume(session, answers))

    print(f"  stop_reason = {result.stop_reason}   steps = {result.steps}")
    print(f"  answer = {result.answer!r}")
    print(f"  hello.txt 存在吗：{(workspace / 'hello.txt').exists()}")
    target = workspace / "hello.txt"
    if target.exists():
        print(f"  内容：{target.read_text(encoding='utf-8')!r}")
    print(f"  记住的规则：{json.dumps(session.get_state('permission_auto_confirm'))}")
    print(f"  还有待恢复的中断吗：{bool(session.get_state(INTERRUPTION_KEY))}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="L1.4 跨进程中断恢复 demo")
    parser.add_argument("--workspace", default="/tmp/hitl-demo")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--deny", action="store_true")
    parser.add_argument("--remember", action="store_true")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace).expanduser().resolve()
    workspace.mkdir(parents=True, exist_ok=True)

    if args.resume:
        return resume(workspace, approve=not args.deny, remember=args.remember)
    return pause(workspace)


if __name__ == "__main__":
    raise SystemExit(main())
