# -*- coding: UTF-8 -*-
"""bash 工具：执行 shell 命令并返回输出。

执行流程：

1. 检查命令是否为空、是否命中危险命令表；
2. 解析工作目录（复用 FileUtils 的 base_dir + 越界保护）；
3. 起子进程，同时读 stdout / stderr（带字节上限，避免被 `yes` 撑爆内存）；
4. 超时则杀掉整个进程组，再收集已产生的输出；
5. 合并输出、按字符数截断，带上退出码返回。
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, AsyncIterator, Optional, Tuple

from mokoko.core.foundation.tool import Tool, ToolCard, ToolOutput
from mokoko.harness.tools.file.file_utils import PathError
from mokoko.harness.tools.shell.shell_utils import ShellUtils


class BashTool(Tool):
    """执行 shell 命令，返回 stdout、stderr 和退出码。"""

    def __init__(
            self,
            base_dir: str | Path = ".",
            allow_outside: bool = False,
            allow_commands=None,
            extra_deny_patterns=None,
    ):
        super().__init__(
            ToolCard(
                name="bash",
                description=(
                    "执行 shell 命令，返回 stdout、stderr 和退出码。"
                    "默认超时 300 秒，输出过大会截断；"
                    "命令会真实修改文件或系统状态，请谨慎使用。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "要执行的 shell 命令"},
                        "timeout": {
                            "type": "integer",
                            "description": (
                                f"超时时间（秒），默认 {ShellUtils.DEFAULT_TIMEOUT}，"
                                f"最大 {ShellUtils.MAX_TIMEOUT}"
                            ),
                        },
                        "workdir": {
                            "type": "string",
                            "description": "工作目录，默认工具的工作目录",
                        },
                        "max_output_chars": {
                            "type": "integer",
                            "description": (
                                f"输出上限（字符），默认 {ShellUtils.DEFAULT_MAX_OUTPUT}，"
                                "0 表示不限制"
                            ),
                        },
                    },
                    "required": ["command"],
                },
                # 执行命令会改共享状态，不参与并发，也不适合重试。
                parallel_safe=False,
                idempotent=False,
            )
        )
        self._shell = ShellUtils(
            base_dir,
            allow_outside,
            allow_commands=allow_commands,
            extra_deny_patterns=extra_deny_patterns,
        )

    def get_call_timeout(self, inputs, *, default_timeout: float) -> float:
        """外层预算 = 命令超时 + 清理宽限，保证有时间杀进程、读残留输出。"""
        timeout = ShellUtils.resolve_timeout(inputs.get("timeout"))
        return float(timeout + ShellUtils.CALL_TIMEOUT_GRACE)

    async def invoke(self, inputs: dict[str, Any], **kwargs) -> ToolOutput:
        command = str(inputs.get("command") or "").strip()
        if not command:
            return self._failure("缺少 command")

        blocked = self._shell.check_command(command)
        if blocked:
            return self._failure(f"禁止执行该命令（{blocked}）：{command}")

        try:
            workdir = self._shell.resolve_workdir(inputs.get("workdir"))
        except PathError as exc:
            return self._failure(str(exc))

        timeout = ShellUtils.resolve_timeout(inputs.get("timeout"))
        max_chars = ShellUtils.resolve_max_output(inputs.get("max_output_chars"))

        try:
            return await self._execute(command, workdir, timeout, max_chars)
        except Exception as exc:  # 起进程失败等意外情况
            return self._failure(f"命令执行失败：{exc}")

    async def stream(self, inputs: dict[str, Any], **kwargs) -> AsyncIterator[ToolOutput]:
        """当前一次返回完整结果；后续可以改成按块产出 stdout。"""
        yield await self.invoke(inputs, **kwargs)

    def render_for_llm(self, output: Any) -> str:
        """命令失败时也要让模型看到输出，而不是只看到一行 error。"""
        if isinstance(output, ToolOutput) and isinstance(output.data, dict):
            content = output.data.get("content")
            if content is not None:
                return str(content)
        return super().render_for_llm(output)

    async def _execute(
            self,
            command: str,
            workdir: Path,
            timeout: int,
            max_chars: int,
    ) -> ToolOutput:
        extra: dict[str, Any] = {}
        if os.name != "nt":
            # 独立进程组，超时时可以连同子进程一起杀掉。
            extra["start_new_session"] = True

        process = await asyncio.create_subprocess_shell(
            command,
            cwd=str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **extra,
        )

        # 先按字符上限估算字节上限（UTF-8 最多 4 字节/字符），
        # 读的时候仍然持续消费管道，避免子进程因缓冲区满而阻塞。
        byte_cap = None if max_chars == 0 else max_chars * 4
        stdout_task = asyncio.create_task(self._read_stream(process.stdout, byte_cap))
        stderr_task = asyncio.create_task(self._read_stream(process.stderr, byte_cap))

        timed_out = False
        try:
            await asyncio.wait_for(process.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            timed_out = True
            await ShellUtils.terminate(process)
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

        stdout, stdout_cut = await self._collect(stdout_task)
        stderr, stderr_cut = await self._collect(stderr_task)

        stdout_text = stdout.decode("utf-8", errors="replace").rstrip("\n")
        stderr_text = stderr.decode("utf-8", errors="replace").rstrip("\n")

        parts = []
        if stdout_text:
            parts.append(stdout_text)
        if stderr_text:
            parts.append("[stderr]\n" + stderr_text)
        body = "\n".join(parts).strip()

        omitted = 0
        if max_chars > 0:
            body, omitted = ShellUtils.truncate(body, max_chars)

        truncated = stdout_cut or stderr_cut or omitted > 0
        returncode = process.returncode

        if timed_out:
            header = f"命令超时（{timeout} 秒），已终止整个进程组。"
        elif returncode not in (0, None):
            header = f"命令退出码：{returncode}"
        else:
            header = ""

        content = "\n".join(part for part in (header, body) if part)
        if not content:
            content = "（命令执行成功，无输出）"
        if truncated:
            content += "\n（输出已截断）"

        success = not timed_out and returncode == 0
        if success:
            error = None
        elif timed_out:
            error = "命令执行超时"
        else:
            error = f"命令退出码 {returncode}"

        return ToolOutput(
            success=success,
            data={
                "content": content,
                "exit_code": returncode,
                "timed_out": timed_out,
                "truncated": truncated,
            },
            error=error,
        )

    @staticmethod
    async def _read_stream(
            stream: asyncio.StreamReader,
            byte_cap: Optional[int],
    ) -> Tuple[bytes, bool]:
        """持续读取一个管道，超过上限后只丢弃、不停止读取。"""
        data = bytearray()
        truncated = False
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                break
            if byte_cap is None:
                data.extend(chunk)
                continue
            remaining = byte_cap - len(data)
            if remaining > 0:
                data.extend(chunk[:remaining])
            if len(chunk) > max(remaining, 0):
                truncated = True
        return bytes(data), truncated

    @staticmethod
    async def _collect(task: asyncio.Task) -> Tuple[bytes, bool]:
        """等读取任务结束；子进程异常残留管道时兜底超时。"""
        try:
            return await asyncio.wait_for(task, timeout=5)
        except Exception:
            task.cancel()
            return b"", True

    @staticmethod
    def _failure(message: str) -> ToolOutput:
        return ToolOutput(success=False, error=message)


__all__ = ["BashTool"]
