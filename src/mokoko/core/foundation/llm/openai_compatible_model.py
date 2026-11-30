# -*- coding: UTF-8 -*-
"""OpenAI Chat Completions 兼容客户端。

用标准库 ``urllib`` 发请求，不额外引入依赖。只要服务端兼容
``POST {base_url}/chat/completions``，就可以直接使用（OpenAI、
DeepSeek、vLLM、Ollama 的 OpenAI 兼容接口等）。

能力：

- ``complete()``：非流式，一次取完整响应；
- ``stream()``：读取 SSE 增量，解析文本、reasoning、tool_call 分片和 usage；
- 只做一次请求，不内置重试；
- 只读取 ``choices[0]`` 的文本、工具调用和 usage。
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from mokoko.core.foundation.llm.model import Model
from mokoko.core.foundation.llm.model_error import ModelError
from mokoko.core.foundation.llm.models import (
    AssistantMessage,
    AssistantMessageChunk,
    BaseMessage,
    ToolCall,
    ToolCallDelta,
    UsageMetadata,
)

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


class OpenAICompatibleModel(Model):
    """兼容 OpenAI Chat Completions 协议的模型客户端。"""

    def __init__(
            self,
            model: str = DEFAULT_MODEL,
            *,
            api_key: Optional[str] = None,
            base_url: str = DEFAULT_BASE_URL,
            timeout: float = 60.0,
            temperature: Optional[float] = None,
            max_tokens: Optional[int] = None,
            headers: Optional[Dict[str, str]] = None,
            extra_body: Optional[Dict[str, Any]] = None,
            stream_include_usage: bool = False,
    ):
        self.model = model
        self.api_key = api_key or ""
        self.base_url = base_url
        self.timeout = max(0.1, float(timeout))
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.headers = dict(headers or {})
        self.extra_body = dict(extra_body or {})
        self.stream_include_usage = bool(stream_include_usage)

        base = self.base_url.rstrip("/")
        self._endpoint = (
            base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        )

    async def complete(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> AssistantMessage:
        payload = self._build_payload(messages, tools, **kwargs)
        data = await asyncio.to_thread(self._post, payload)
        return self._parse(data)

    def _build_payload(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [message.to_openai_dict() for message in messages],
        }
        if tools:
            payload["tools"] = list(tools)
            payload.setdefault("tool_choice", "auto")
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        payload.update(self.extra_body)
        payload.update(kwargs)
        return payload

    async def stream(
            self,
            messages: Sequence[BaseMessage],
            tools: Optional[Sequence[Dict[str, Any]]] = None,
            **kwargs: Any,
    ) -> AsyncIterator[AssistantMessageChunk]:
        """真正的 SSE 流式读取。

        用一个后台线程执行阻塞的 ``urlopen``，逐行把 SSE 数据放进 asyncio
        队列，主协程再解析 ``data:`` 行。这样不引入额外 HTTP 依赖。
        """
        payload = self._build_payload(messages, tools, **kwargs)
        payload["stream"] = True
        if self.stream_include_usage:
            payload.setdefault("stream_options", {"include_usage": True})

        async for line in self._iter_stream_lines(payload):
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                parsed = json.loads(data)
            except json.JSONDecodeError as exc:
                raise ModelError("模型流式返回了非法 JSON") from exc
            if not isinstance(parsed, dict):
                continue
            chunk = self._parse_stream_chunk(parsed)
            if chunk is not None:
                yield chunk

    async def _iter_stream_lines(
            self,
            payload: Dict[str, Any],
    ) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def worker() -> None:
            try:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                headers = {
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                    **self.headers,
                }
                if self.api_key:
                    headers["Authorization"] = f"Bearer {self.api_key}"
                request = Request(self._endpoint, data=body, headers=headers, method="POST")
                with urlopen(request, timeout=self.timeout) as response:
                    for raw_line in response:
                        loop.call_soon_threadsafe(
                            queue.put_nowait,
                            raw_line.decode("utf-8", errors="replace"),
                        )
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", errors="replace")[:500]
                except Exception:
                    pass
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ModelError(
                        f"模型流式请求失败（HTTP {exc.code}）：{detail or exc.reason}",
                        status=exc.code,
                        body=detail,
                    ),
                )
            except (URLError, TimeoutError, OSError) as exc:
                reason = getattr(exc, "reason", exc)
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ModelError(f"模型流式请求失败：{reason}"),
                )
            except Exception as exc:  # noqa: BLE001 - 后台线程必须把异常送回协程
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ModelError(f"模型流式请求失败：{exc}"),
                )

        task = asyncio.create_task(asyncio.to_thread(worker))
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    @classmethod
    def _parse_stream_chunk(cls, data: Dict[str, Any]) -> Optional[AssistantMessageChunk]:
        choices = data.get("choices")
        choices = choices if isinstance(choices, list) else []
        usage = cls._parse_usage(data.get("usage"), data.get("model"))
        if not choices:
            if usage is not None:
                return AssistantMessageChunk(
                    usage_metadata=usage,
                    response_id=data.get("id"),
                    response_model=data.get("model"),
                    raw=data,
                )
            return None

        choice = choices[0] if isinstance(choices[0], dict) else {}
        delta = choice.get("delta")
        delta = delta if isinstance(delta, dict) else {}

        deltas: List[ToolCallDelta] = []
        for item in delta.get("tool_calls") or []:
            if not isinstance(item, dict):
                continue
            function = item.get("function")
            function = function if isinstance(function, dict) else {}
            deltas.append(ToolCallDelta(
                index=int(item.get("index") or 0),
                id=item.get("id"),
                name=function.get("name") or "",
                arguments=function.get("arguments") or "",
            ))

        content = delta.get("content")
        content = content if isinstance(content, str) else ""
        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
        reasoning = reasoning if isinstance(reasoning, str) else ""

        return AssistantMessageChunk(
            content=content,
            reasoning_content=reasoning,
            tool_call_deltas=deltas,
            finish_reason=choice.get("finish_reason"),
            usage_metadata=usage,
            response_id=data.get("id"),
            response_model=data.get("model"),
            raw=data,
        )

    def _post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            **self.headers,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        request = Request(self._endpoint, data=body, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            message = f"模型请求失败（HTTP {exc.code}）：{detail or exc.reason}"
            raise ModelError(message, status=exc.code, body=detail) from exc
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                raise ModelError(f"模型请求超时（{self.timeout:g} 秒）") from exc
            raise ModelError(f"模型请求失败：{reason}") from exc

        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelError("模型返回的不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise ModelError("模型返回格式不正确：根节点不是对象")
        return data

    @classmethod
    def _parse(cls, data: Dict[str, Any]) -> AssistantMessage:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelError(
                "模型返回缺少 choices",
                body=json.dumps(data, ensure_ascii=False)[:500],
            )

        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}

        tool_calls: List[ToolCall] = []
        for index, item in enumerate(message.get("tool_calls") or []):
            if not isinstance(item, dict):
                continue
            call = ToolCall.from_openai_dict(item)
            if not call.id:
                call.id = f"call_{index}"
            tool_calls.append(call)

        content = message.get("content")
        if content is None:
            content = ""

        return AssistantMessage(
            content=content,
            tool_calls=tool_calls or None,
            finish_reason=choice.get("finish_reason") or "null",
            reasoning_content=message.get("reasoning_content"),
            parser_content=message.get("parser_content"),
            usage_metadata=cls._parse_usage(data.get("usage"), data.get("model")),
            prompt_token_ids=data.get("prompt_token_ids"),
            completion_token_ids=message.get("completion_token_ids"),
            logprobs=choice.get("logprobs"),
            response_id=data.get("id"),
            response_model=data.get("model"),
            provider_content=data,
        )

    @staticmethod
    def _parse_usage(usage: Any, model: Any) -> Optional[UsageMetadata]:
        if not isinstance(usage, dict):
            return None
        prompt_details = usage.get("prompt_tokens_details")
        prompt_details = prompt_details if isinstance(prompt_details, dict) else {}
        completion_details = usage.get("completion_tokens_details")
        completion_details = completion_details if isinstance(completion_details, dict) else {}
        cached_tokens = prompt_details.get("cached_tokens")
        return UsageMetadata(
            model_name=str(model or ""),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=int(usage.get("total_tokens") or 0),
            cache_tokens=int(cached_tokens or 0),
            cache_read_tokens=int(cached_tokens) if cached_tokens is not None else None,
            reasoning_tokens=int(completion_details.get("reasoning_tokens") or 0),
        )

    @classmethod
    def from_env(cls, model: Optional[str] = None, **kwargs: Any) -> "OpenAICompatibleModel":
        """从 OPENAI_* 环境变量构造，适合本地调试。"""
        return cls(
            model or os.getenv("OPENAI_MODEL") or DEFAULT_MODEL,
            api_key=kwargs.pop("api_key", None) or os.getenv("OPENAI_API_KEY") or "",
            base_url=kwargs.pop("base_url", None)
            or os.getenv("OPENAI_BASE_URL")
            or DEFAULT_BASE_URL,
            **kwargs,
        )


__all__ = ["OpenAICompatibleModel", "DEFAULT_BASE_URL", "DEFAULT_MODEL"]
