# -*- coding: UTF-8 -*-
"""Mokoko 命令行入口。

启动时：

1. 从环境变量或 DSH 凭据读取 DeepSeek 配置；
2. 创建只读文件工具 + web fetch（可选写工具/shell）；
3. 创建 ReActAgent + Session；
4. 进入交互式命令行，支持流式输出。

使用：

    mokoko                                  # 安装后的命令
    .venv/bin/python -m mokoko.cli          # 不装也能跑
    .venv/bin/python src/main.py            # 兼容旧入口
    .venv/bin/python -m mokoko.cli --debug
    .venv/bin/python -m mokoko.cli --allow-write

命令：

    /help    查看帮助
    /new     新建会话
    /clear   清空当前会话历史
    /exit    退出
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import traceback
import uuid
from pathlib import Path
from typing import Dict, Optional

from mokoko.core.context_engine import ContextEngine, ContextEngineConfig
from mokoko.core.foundation.llm import OpenAICompatibleModel
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.harness.security.permission import (
    PermissionDecision,
    PermissionEngine,
    PermissionHook,
    ToolPermissionHook,
)
from mokoko.core.runner import AgentRunner
from mokoko.core.session import (
    Checkpointer,
    InMemoryCheckpointer,
    JsonFileCheckpointer,
    Session,
)
from mokoko.core.single_agent.trace import JsonlTraceWriter
from mokoko.core.single_agent import (
    AgentStreamEvent,
    InterruptAnswer,
    ReActAgent,
)
from mokoko.harness.tools import (
    create_read_only_tools,
    create_shell_tools,
    create_web_tools,
    create_write_tools,
)

DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MAX_STEPS = 8

logger = logging.getLogger("mokoko.cli")


def _read_dsh_refs() -> Dict[str, str]:
    """从 ~/.dsh/.credentials.yaml 的 refs 段读取引用。

    不引入 PyYAML，只解析 refs 下的简单 ``key: value`` 行。
    """
    path = Path.home() / ".dsh" / ".credentials.yaml"
    if not path.exists():
        return {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}

    refs: Dict[str, str] = {}
    in_refs = False
    for raw in lines:
        stripped = raw.strip()
        if stripped == "refs:":
            in_refs = True
            continue
        if not in_refs:
            continue
        if raw and not raw.startswith((" ", "\t")):
            break
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        value = value.strip().strip("\"'")
        if key and value:
            refs[key] = value
    return refs


def resolve_model_settings(
        model_override: Optional[str] = None,
        base_url_override: Optional[str] = None,
) -> Dict[str, str]:
    """按 CLI → env → DSH refs → 默认值解析 DeepSeek 配置。"""
    dsh_refs = _read_dsh_refs()
    api_key = (
        os.getenv("DEEPSEEK_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or dsh_refs.get("DEEPSEEK_API_KEY")
        or dsh_refs.get("CC_SWITCH_DSH_DEEPSEEK_V4_PRO")
        or ""
    )
    base_url = (
        base_url_override
        or os.getenv("DEEPSEEK_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or DEFAULT_BASE_URL
    ).rstrip("/")
    model = (
        model_override
        or os.getenv("DEEPSEEK_MODEL")
        or os.getenv("OPENAI_MODEL")
        or DEFAULT_MODEL
    )
    if not api_key:
        raise RuntimeError(
            "没有找到 DeepSeek API Key。请设置 DEEPSEEK_API_KEY，"
            "或在 ~/.dsh/.credentials.yaml 的 refs 中配置 DEEPSEEK_API_KEY。"
        )
    return {"api_key": api_key, "base_url": base_url, "model": model}


def build_agent(
        settings: Dict[str, str],
        workspace: Path,
        *,
        allow_write: bool = False,
        hitl: bool = False,
        max_steps: int = DEFAULT_MAX_STEPS,
        checkpointer: Optional[Checkpointer] = None,
) -> ReActAgent:
    registry = ToolRegistry()
    for tool in create_read_only_tools(base_dir=workspace):
        registry.register(tool)
    for tool in create_web_tools():
        registry.register(tool)

    tool_hooks = []
    if allow_write or hitl:
        for tool in create_write_tools(base_dir=workspace):
            registry.register(tool)
        for tool in create_shell_tools(base_dir=workspace):
            registry.register(tool)
    else:
        # 默认只读；即使将来误加危险工具，也有权限 Hook 兜底。
        tool_hooks.append(
            PermissionHook(deny_tools={"bash", "write_file", "edit_file"})
        )

    if hitl:
        # 审批模式：只读工具直接放行；写文件/命令类工具暂停，等人确认。
        rules = {
            tool.card.name: PermissionDecision.ALLOW
            for tool in registry.list()
        }
        for name in ("write_file", "edit_file", "bash"):
            if registry.get(name) is not None:
                rules[name] = PermissionDecision.ASK
        tool_hooks = [
            ToolPermissionHook(
                PermissionEngine(rules),
                interrupt_on_ask=True,
            )
        ]

    model = OpenAICompatibleModel(
        model=settings["model"],
        api_key=settings["api_key"],
        base_url=settings["base_url"],
        timeout=120.0,
    )
    return ReActAgent(
        model,
        registry,
        checkpointer=checkpointer or InMemoryCheckpointer(),
        tool_hooks=tool_hooks,
        max_steps=max_steps,
        context_engine=ContextEngine(ContextEngineConfig(
            default_window_round_num=20,
            tool_result_max_chars=6000,
            compression_strategy="truncate",
            compression_keep_recent_rounds=4,
        )),
        system_prompt=(
            "你是 Mokoko 命令行助手。你可以使用文件工具和 fetch_webpage 获取信息；"
            "需要执行操作时调用工具，拿到结果后继续推理。"
            "回答要简洁、准确，不要编造工具结果。"
        ),
    )


def make_checkpointer(store: Optional[Path]) -> Checkpointer:
    """--store 给了目录就落盘，否则只在内存里留一个进程的生命周期。"""
    if store is None:
        return InMemoryCheckpointer()
    return JsonFileCheckpointer(store)


def open_session(runner: AgentRunner, session_id: Optional[str]) -> Session:
    """--session 给了 id 就从快照恢复，否则新建一个。"""
    if not session_id:
        return runner.create_session()
    session = runner.load_session(session_id)
    if session is None:
        raise RuntimeError(f"找不到会话 {session_id}，检查 --store 指到的是不是同一个目录")
    return session


HELP_TEXT = """可用命令：
  /help    查看帮助
  /new     新建会话
  /clear   清空当前会话历史
  /exit    退出
"""


def _print_event(event: AgentStreamEvent, *, debug: bool) -> bool:
    """打印一个流式事件；返回是否已经打印过正文。"""
    if event.type == "llm.delta":
        print(event.payload.get("content", ""), end="", flush=True)
        return True
    if event.type == "llm.reasoning":
        if debug:
            print(f"\n[思考] {event.payload.get('content', '')}", flush=True)
        return False
    if event.type == "tool.start":
        payload = event.payload
        print(
            f"\n[工具] {payload.get('name')}({payload.get('arguments')})",
            flush=True,
        )
        return False
    if event.type == "tool.result":
        payload = event.payload
        content = str(payload.get("content") or "")
        if len(content) > 500:
            content = content[:500] + "…"
        print(f"[结果] {content}", flush=True)
        return False
    if event.type == "interrupt":
        requests = event.payload.get("requests") or []
        names = ", ".join(str(item.get("tool_name")) for item in requests) or "(未知)"
        print(f"\n[中断] 需要人工确认：{names}", flush=True)
        return False
    if event.type == "error":
        print(f"\n[错误] {event.payload.get('message')}", flush=True)
        return False
    if event.type == "final":
        if debug:
            print(
                f"\n[完成] steps={event.payload.get('steps')} "
                f"stop_reason={event.payload.get('stop_reason')}",
                flush=True,
            )
        return False
    return False


async def chat_loop(
        runner: AgentRunner,
        session: Session,
        *,
        debug: bool,
        hitl: bool = False,
        trace_path: Optional[Path] = None,
) -> None:
    agent = runner.agent
    print("Mokoko 交互模式。输入 /help 查看命令，/exit 退出。", flush=True)
    while True:
        try:
            message = await asyncio.to_thread(input, "\n你> ")
        except (EOFError, KeyboardInterrupt):
            print("\n再见。", flush=True)
            return

        message = message.strip()
        if not message:
            continue
        if message in {"/exit", "/quit"}:
            print("再见。", flush=True)
            return
        if message == "/help":
            print(HELP_TEXT, flush=True)
            continue
        if message == "/new":
            session = runner.create_session()
            print(f"已新建会话：{session.get_session_id()}", flush=True)
            continue
        if message == "/clear":
            session.clear_messages()
            session.commit()   # 清空也要落盘，否则重启又回来了
            print("已清空当前会话历史。", flush=True)
            continue

        print("Mokoko> ", end="", flush=True)
        printed_content = False
        interrupted = False
        pending_requests = []
        run_id = uuid.uuid4().hex[:12]
        writer = JsonlTraceWriter(trace_path, run_id=run_id) if trace_path else None
        if writer is not None and debug:
            print(f"\n[trace] {writer.path} (run_id={run_id})", flush=True)
        try:
            async for event in runner.stream(message, session=session, run_id=run_id):
                if writer is not None:
                    writer.write(event)
                if event.type == "interrupt":
                    interrupted = True
                    pending_requests = event.payload.get("requests") or []
                if _print_event(event, debug=debug):
                    printed_content = True
                if event.type == "final" and not printed_content:
                    answer = event.payload.get("answer") or ""
                    if answer:
                        print(answer, end="", flush=True)
        except Exception as exc:  # noqa: BLE001 - CLI 需要继续下一轮
            print(f"\n[错误] {exc}", flush=True)
            if debug:
                traceback.print_exc()
        if writer is not None:
            writer.close()
        if interrupted:
            # 中断现场还留在 Session 里，直接继续会触发 run() 的守卫。
            if hitl and pending_requests:
                answers = await _ask_approvals(pending_requests)
                if writer is not None:
                    writer.write_record("interrupt.answers", {
                        "answers": [answer.to_dict() for answer in answers],
                    })
                try:
                    result = await runner.resume(session, answers)
                except Exception as exc:  # noqa: BLE001 - 恢复失败要能继续用 CLI
                    print(f"\n[恢复失败] {exc}", flush=True)
                else:
                    if writer is not None:
                        writer.write_record("resume.result", result.to_dict())
                    if result.answer:
                        print(f"\n{result.answer}", flush=True)
                    if result.stop_reason == "interrupted":
                        print("\n又触发了新的中断，本轮先停下。", flush=True)
            else:
                print(
                    "\n本轮已暂停：用 --hitl 启动可以就地审批，"
                    "否则请调用 agent.resume() 恢复。",
                    flush=True,
                )
        print(flush=True)


async def _ask_approvals(requests: list) -> list:
    """逐个询问待确认的工具调用，返回 resume() 需要的答案。"""
    answers = []
    print(flush=True)
    for request in requests:
        print(
            f"[审批] {request.get('tool_name')}  参数：{request.get('arguments')}",
            flush=True,
        )
        while True:
            try:
                raw = await asyncio.to_thread(
                    input, "  允许执行？[y]是 / [n]否 / [a]以后都允许：",
                )
            except (EOFError, KeyboardInterrupt):
                raw = "n"  # 输入中断按拒绝处理（fail closed）
            choice = (raw or "").strip().lower()
            if choice in {"y", "n", "a"}:
                break
            print("  请输入 y / n / a", flush=True)
        answers.append(InterruptAnswer(
            tool_call_id=str(request.get("tool_call_id") or ""),
            approved=choice != "n",
            remember=choice == "a",
        ))
    return answers


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="mokoko", description="Mokoko ReActAgent 命令行")
    parser.add_argument("--debug", action="store_true", default=os.getenv("MOKOKO_DEBUG") == "1")
    parser.add_argument("--workspace", default=os.getenv("MOKOKO_WORKSPACE", "."))
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="开放 write_file / edit_file / bash（默认只读）",
    )
    parser.add_argument(
        "--hitl",
        action="store_true",
        help="审批模式：写文件和命令类工具执行前先问你（隐含开放这些工具）",
    )
    parser.add_argument(
        "--store",
        default=os.getenv("MOKOKO_STORE"),
        help="会话快照目录；给了就落盘，可用 --session 恢复",
    )
    parser.add_argument(
        "--session",
        default=os.getenv("MOKOKO_SESSION"),
        help="要恢复的 session_id（配合 --store）",
    )
    parser.add_argument(
        "--trace",
        nargs="?",
        const=".mokoko/trace.jsonl",
        default=None,
        help="把每轮事件写成 JSONL（默认 .mokoko/trace.jsonl）",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    workspace = Path(args.workspace).expanduser().resolve()

    try:
        settings = resolve_model_settings(args.model, args.base_url)
    except RuntimeError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    store = Path(args.store).expanduser().resolve() if args.store else None
    agent = build_agent(
        settings,
        workspace,
        allow_write=args.allow_write,
        hitl=args.hitl,
        max_steps=args.max_steps,
        checkpointer=make_checkpointer(store),
    )
    runner = AgentRunner(agent)
    try:
        session = open_session(runner, args.session)
    except RuntimeError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print("Mokoko ReActAgent")
    print(f"  model:    {settings['model']}")
    print(f"  base_url: {settings['base_url']}")
    print(f"  workspace:{workspace}")
    print(f"  tools:    {', '.join(tool.card.name for tool in agent.tool_registry.list())}")
    mode = "读写 + shell" if (args.allow_write or args.hitl) else "只读"
    if args.hitl:
        mode += " + 审批"
    print(f"  mode:     {mode}")
    print(f"  session:  {session.get_session_id()}")
    print(f"  store:    {store or '内存（退出即丢）'}")
    if store is not None:
        print(f"  恢复：  mokoko --store {store} --session {session.get_session_id()}")
    if args.hitl:
        print("  提示：写文件和命令执行会先请求你的批准（y/n/a）。", flush=True)
    elif args.allow_write:
        print("  警告：已开放写文件和 shell 工具。", flush=True)

    try:
        asyncio.run(chat_loop(
            runner,
            session,
            debug=args.debug,
            hitl=args.hitl,
            trace_path=Path(args.trace).expanduser() if args.trace else None,
        ))
    except KeyboardInterrupt:
        print("\n再见。", flush=True)


if __name__ == "__main__":
    main()
