# -*- coding: UTF-8 -*-
"""Mokoko 命令行入口。

启动时：

1. 从环境变量或 DSH 凭据读取 DeepSeek 配置；
2. 创建只读文件工具 + web fetch（可选写工具/shell）；
3. 创建 ReActAgent + Session；
4. 进入交互式命令行，支持流式输出。

使用：

    .venv/bin/python src/main.py
    .venv/bin/python src/main.py --debug
    .venv/bin/python src/main.py --allow-write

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
from pathlib import Path
from typing import Dict, Optional

from mokoko.core.context_engine import ContextEngine, ContextEngineConfig
from mokoko.core.foundation.llm import OpenAICompatibleModel
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.harness.security.permission import PermissionHook
from mokoko.core.session import InMemoryCheckpointer, Session, create_agent_session
from mokoko.core.single_agent import AgentStreamEvent, ReActAgent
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


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
def build_agent(
        settings: Dict[str, str],
        workspace: Path,
        *,
        allow_write: bool = False,
        max_steps: int = DEFAULT_MAX_STEPS,
) -> ReActAgent:
    registry = ToolRegistry()
    for tool in create_read_only_tools(base_dir=workspace):
        registry.register(tool)
    for tool in create_web_tools():
        registry.register(tool)

    tool_hooks = []
    if allow_write:
        for tool in create_write_tools(base_dir=workspace):
            registry.register(tool)
        for tool in create_shell_tools(base_dir=workspace):
            registry.register(tool)
    else:
        # 默认只读；即使将来误加危险工具，也有权限 Hook 兜底。
        tool_hooks.append(
            PermissionHook(deny_tools={"bash", "write_file", "edit_file"})
        )

    model = OpenAICompatibleModel(
        model=settings["model"],
        api_key=settings["api_key"],
        base_url=settings["base_url"],
        timeout=120.0,
    )
    return ReActAgent(
        model,
        registry,
        checkpointer=InMemoryCheckpointer(),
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


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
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


async def chat_loop(agent: ReActAgent, session: Session, *, debug: bool) -> None:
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
            session = create_agent_session(checkpointer=agent.checkpointer)
            print(f"已新建会话：{session.get_session_id()}", flush=True)
            continue
        if message == "/clear":
            session.clear_messages()
            print("已清空当前会话历史。", flush=True)
            continue

        print("Mokoko> ", end="", flush=True)
        printed_content = False
        try:
            async for event in agent.stream(message, session=session):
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
        print(flush=True)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mokoko ReActAgent 命令行")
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
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    try:
        settings = resolve_model_settings(args.model, args.base_url)
    except RuntimeError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    workspace = Path(args.workspace).expanduser().resolve()
    agent = build_agent(
        settings,
        workspace,
        allow_write=args.allow_write,
        max_steps=args.max_steps,
    )
    session = create_agent_session(checkpointer=agent.checkpointer)

    print("Mokoko ReActAgent")
    print(f"  model:    {settings['model']}")
    print(f"  base_url: {settings['base_url']}")
    print(f"  workspace:{workspace}")
    print(f"  tools:    {', '.join(tool.card.name for tool in agent.tool_registry.list())}")
    print(f"  mode:     {'读写 + shell' if args.allow_write else '只读'}")
    print(f"  session:  {session.get_session_id()}")
    if args.allow_write:
        print("  警告：已开放写文件和 shell 工具。", flush=True)

    try:
        asyncio.run(chat_loop(agent, session, debug=args.debug))
    except KeyboardInterrupt:
        print("\n再见。", flush=True)


if __name__ == "__main__":
    main()
