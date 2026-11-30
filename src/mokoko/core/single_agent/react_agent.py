# -*- coding: UTF-8 -*-
"""最简单的 ReAct Agent：模型 → 工具 → 模型。

循环逻辑只有一条主线：

1. 把 system prompt、用户输入、工具描述交给模型；
2. 模型如果发起工具调用，就交给 ``ToolExecutor`` 执行；
3. 把每个工具结果作为 ``ToolMessage`` 追加回消息列表；
4. 模型不再调用工具时，返回最终回答；超过最大步数则停止。

上下文由 ``ContextEngine`` 在每次模型调用前裁剪，Session 保存完整历史。
``run()`` 是非流式入口，``stream()`` 是逐帧输出入口。
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Dict, List, Optional

from mokoko.core.context_engine import ContextEngine, ContextEngineConfig
from mokoko.core.foundation.llm import (
    AssistantMessage,
    BaseMessage,
    StreamAccumulator,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from mokoko.core.foundation.llm.model import Model
from mokoko.core.foundation.llm.model_error import ModelError
from mokoko.core.foundation.tool import (
    ToolCall,
    ToolExposure,
    ToolExecutor,
    ToolHook,
    ToolRegistry,
    ToolResult,
)
from mokoko.core.session import Checkpointer, Session, create_agent_session
from mokoko.core.single_agent.models import (
    AgentStreamEvent,
    AgentStreamEventType,
    AgentResult,
)

DEFAULT_SYSTEM_PROMPT = (
    "你是一个会使用工具的助手。需要外部信息或执行操作时，调用提供的工具；"
    "拿到工具结果后继续推理。信息足够时直接给出最终回答，不要编造工具结果。"
)
DEFAULT_MAX_STEPS = 8


class ReActAgent:
    """一个最小可用的 ReAct Agent。"""

    def __init__(
            self,
            model: Model,
            tool_registry: ToolRegistry,
            *,
            tool_executor: Optional[ToolExecutor] = None,
            system_prompt: Optional[str] = None,
            max_steps: int = DEFAULT_MAX_STEPS,
            context_engine: Optional[ContextEngine] = None,
            context_config: Optional[ContextEngineConfig] = None,
            checkpointer: Optional[Checkpointer] = None,
            tool_hooks: Optional[List[ToolHook]] = None,
    ):
        self.model = model
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor or ToolExecutor(tool_registry, hooks=tool_hooks)
        if tool_executor is not None and tool_hooks:
            self.tool_executor.set_hooks(tool_hooks)
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.max_steps = max(1, int(max_steps))
        self.context_engine = context_engine or ContextEngine(context_config)
        self.checkpointer = checkpointer

    @staticmethod
    def _prepare_messages(session: Session, system_prompt: str) -> List[BaseMessage]:
        """从 Session 取历史；没有 system 时补当前 system prompt。"""
        messages = session.get_messages()
        if not any(message.role == "system" for message in messages):
            messages = [SystemMessage(content=system_prompt), *messages]
        return messages

    def _ensure_session(self, session: Optional[Session]) -> Session:
        if session is None:
            return create_agent_session(checkpointer=self.checkpointer)
        if self.checkpointer is not None and not session.has_checkpointer():
            session.attach_checkpointer(self.checkpointer)
        return session

    @staticmethod
    def _normalize_calls(
            response: AssistantMessage,
            step: int,
    ) -> List[ToolCall]:
        calls: List[ToolCall] = []
        for index, call in enumerate(response.tool_calls or []):
            call_id = call.id or f"call_{step}_{index}"
            call.id = call_id
            calls.append(ToolCall(
                id=call_id,
                name=call.name,
                arguments=call.arguments,
            ))
        return calls

    async def _call_model(
            self,
            messages: List[BaseMessage],
            tools: List[Dict[str, Any]],
    ) -> AssistantMessage:
        """调用模型；遇到 context overflow 时压缩窗口并重试一次。"""
        context_window = self.context_engine.build_window(messages, tools=tools)
        try:
            return await self.model.complete(
                context_window.get_messages(),
                tools=context_window.get_tools() or None,
            )
        except ModelError as exc:
            if not self.context_engine.is_context_overflow_error(exc):
                raise
            compressed = self.context_engine.build_compressed_window(messages, tools=tools)
            return await self.model.complete(
                compressed.get_messages(),
                tools=compressed.get_tools() or None,
            )

    @staticmethod
    def _final_payload(
            answer: str,
            stop_reason: str,
            steps: int,
            session: Session,
            tool_results: List[ToolResult],
    ) -> Dict[str, Any]:
        return {
            "answer": answer,
            "stop_reason": stop_reason,
            "steps": steps,
            "session_id": session.get_session_id(),
            "tool_results": [result.to_dict() for result in tool_results],
        }

    async def run(
            self,
            user_input: str,
            session: Optional[Session] = None,
    ) -> AgentResult:
        """跑一轮 ReAct；传入同一个 Session 即可多轮对话。"""
        session = self._ensure_session(session)
        session.pre_run()
        messages = self._prepare_messages(session, self.system_prompt)
        messages.append(UserMessage(content=str(user_input)))
        session.set_messages(messages)

        tools = self.tool_registry.convert_to_tool_info(exposure=ToolExposure.DIRECT)
        tool_results: List[ToolResult] = []
        last_content = ""
        steps = 0

        for step in range(1, self.max_steps + 1):
            steps = step
            try:
                response: AssistantMessage = await self._call_model(messages, tools)
            except ModelError as exc:
                session.set_messages(messages)
                session.post_run()
                return AgentResult(
                    answer=last_content,
                    messages=messages,
                    tool_results=tool_results,
                    steps=steps,
                    stop_reason="model_error",
                    error=str(exc),
                    session_id=session.get_session_id(),
                    session=session,
                )

            answer_text = response.content_text()
            last_content = answer_text or last_content
            messages.append(response)
            session.set_messages(messages)

            # 没有工具调用：本轮就是最终回答。
            if not response.tool_calls:
                session.post_run()
                return AgentResult(
                    answer=answer_text,
                    messages=messages,
                    tool_results=tool_results,
                    steps=steps,
                    stop_reason="final",
                    session_id=session.get_session_id(),
                    session=session,
                )

            calls = self._normalize_calls(response, step)
            results = await self.tool_executor.execute(calls, session=session)
            tool_results.extend(results)

            for result in results:
                messages.append(ToolMessage(
                    content=result.content,
                    tool_call_id=result.call_id,
                ))
            session.set_messages(messages)

        session.post_run()
        return AgentResult(
            answer=last_content or "已达到最大步数，未能得到最终答案。",
            messages=messages,
            tool_results=tool_results,
            steps=steps,
            stop_reason="max_steps",
            session_id=session.get_session_id(),
            session=session,
        )

    async def stream(
            self,
            user_input: str,
            session: Optional[Session] = None,
    ) -> AsyncIterator[AgentStreamEvent]:
        """流式执行一轮 ReAct，逐帧产出 AgentStreamEvent。

        事件类型：

        - ``llm.delta``：文本增量；
        - ``llm.reasoning``：推理内容增量；
        - ``tool.start``：开始执行某个工具；
        - ``tool.result``：工具结果；
        - ``final``：本轮结束；
        - ``error``：模型错误。
        """
        session = self._ensure_session(session)
        session.pre_run()
        messages = self._prepare_messages(session, self.system_prompt)
        messages.append(UserMessage(content=str(user_input)))
        session.set_messages(messages)

        tools = self.tool_registry.convert_to_tool_info(exposure=ToolExposure.DIRECT)
        tool_results: List[ToolResult] = []
        last_content = ""
        steps = 0

        for step in range(1, self.max_steps + 1):
            steps = step
            context_window = self.context_engine.build_window(messages, tools=tools)
            accumulator = StreamAccumulator()
            emitted_output = False
            overflow_retried = False

            while True:
                try:
                    async for chunk in self.model.stream(
                            context_window.get_messages(),
                            tools=context_window.get_tools() or None,
                    ):
                        accumulator.add(chunk)
                        if chunk.content:
                            emitted_output = True
                            yield AgentStreamEvent(
                                type=AgentStreamEventType.LLM_DELTA,
                                index=step,
                                payload={"content": chunk.content, "step": step},
                            )
                        if chunk.reasoning_content:
                            emitted_output = True
                            yield AgentStreamEvent(
                                type=AgentStreamEventType.LLM_REASONING,
                                index=step,
                                payload={"content": chunk.reasoning_content, "step": step},
                            )
                        if chunk.has_output():
                            emitted_output = True
                    break
                except ModelError as exc:
                    # 只在还没有任何输出时尝试一次“压缩窗口后重试”。
                    if (
                            not overflow_retried
                            and not emitted_output
                            and self.context_engine.is_context_overflow_error(exc)
                    ):
                        overflow_retried = True
                        context_window = self.context_engine.build_compressed_window(
                            messages, tools=tools,
                        )
                        accumulator = StreamAccumulator()
                        continue

                    session.set_messages(messages)
                    session.post_run()
                    yield AgentStreamEvent(
                        type=AgentStreamEventType.ERROR,
                        index=step,
                        payload={
                            "message": str(exc),
                            "stop_reason": "model_error",
                            "steps": step,
                            "session_id": session.get_session_id(),
                        },
                    )
                    return

            response = accumulator.message()
            answer_text = response.content_text()
            last_content = answer_text or last_content
            messages.append(response)
            session.set_messages(messages)

            if not response.tool_calls:
                session.post_run()
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=step,
                    payload=self._final_payload(
                        answer_text, "final", step, session, tool_results,
                    ),
                )
                return

            calls = self._normalize_calls(response, step)
            for call in calls:
                yield AgentStreamEvent(
                    type=AgentStreamEventType.TOOL_START,
                    index=step,
                    payload=call.to_dict(),
                )

            results = await self.tool_executor.execute(calls, session=session)
            tool_results.extend(results)

            for result in results:
                yield AgentStreamEvent(
                    type=AgentStreamEventType.TOOL_RESULT,
                    index=step,
                    payload=result.to_dict(),
                )
                messages.append(ToolMessage(
                    content=result.content,
                    tool_call_id=result.call_id,
                ))
            session.set_messages(messages)

        session.post_run()
        yield AgentStreamEvent(
            type=AgentStreamEventType.FINAL,
            index=steps,
            payload=self._final_payload(
                last_content or "已达到最大步数，未能得到最终答案。",
                "max_steps",
                steps,
                session,
                tool_results,
            ),
        )


__all__ = [
    "ReActAgent",
    "AgentResult",
    "AgentStreamEvent",
    "AgentStreamEventType",
    "DEFAULT_SYSTEM_PROMPT",
    "DEFAULT_MAX_STEPS",
]
