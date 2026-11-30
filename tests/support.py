# -*- coding: UTF-8 -*-
"""测试辅助：假工具、异步运行和本地 HTTP 服务。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict

from mokoko.core.foundation.tool import Tool, ToolCard, ToolOutput


def run(coro):
    """在同步测试里跑一个协程。"""
    return asyncio.run(coro)


class FakeTool(Tool):
    """可配置延迟、异常和超时的假工具。"""

    active = 0
    max_active = 0

    def __init__(
            self,
            name: str,
            *,
            delay: float = 0.0,
            fail_times: int = 0,
            exc_type: type = RuntimeError,
            parallel_safe: bool = True,
            idempotent: bool = True,
            timeout: float | None = None,
            properties: Dict[str, Any] | None = None,
            fail_output: bool = False,
    ):
        super().__init__(ToolCard(
            name=name,
            description=name,
            input_params={},
            parallel_safe=parallel_safe,
            idempotent=idempotent,
            properties=properties or {},
        ))
        self.delay = delay
        self.fail_times = fail_times
        self.exc_type = exc_type
        self.timeout = timeout
        self.fail_output = fail_output
        self.calls = 0
        self.events = []

    async def invoke(self, inputs, **kwargs):
        self.calls += 1
        self.events.append(("start", time.monotonic(), dict(inputs)))
        type(self).active += 1
        type(self).max_active = max(type(self).max_active, type(self).active)
        try:
            if self.calls <= self.fail_times:
                raise self.exc_type("boom")
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail_output:
                return ToolOutput(success=False, error="business error")
            return ToolOutput(success=True, data={"content": f"{self.card.name}:{self.calls}"})
        finally:
            type(self).active -= 1
            self.events.append(("end", time.monotonic(), dict(inputs)))

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)

    def get_call_timeout(self, inputs, *, default_timeout):
        return self.timeout if self.timeout is not None else default_timeout


@contextlib.contextmanager
def http_server(responder: Callable[[Dict[str, Any], Dict[str, Any]], Any]):
    """起一个本地 HTTP 服务；responder 返回 dict 或 (status, body, content_type)。"""
    state: Dict[str, Any] = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            state["requests"].append({
                "headers": dict(self.headers),
                "payload": payload,
            })

            result = responder(payload, state)
            if isinstance(result, tuple):
                status, body, content_type = result
            else:
                status, body, content_type = 200, result, "application/json"
            if isinstance(body, str):
                body = body.encode("utf-8")
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")

            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1", state
    finally:
        server.shutdown()
        server.server_close()


__all__ = ["run", "FakeTool", "http_server"]
