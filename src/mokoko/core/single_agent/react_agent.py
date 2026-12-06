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

import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional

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
    grant_tool_calls,
    remember_tool,
    ToolExposure,
    ToolExecutor,
    ToolHook,
    ToolInterrupt,
    ToolRegistry,
    ToolResult,
)
from mokoko.core.session import Checkpointer, Session, create_agent_session
from mokoko.core.single_agent.control import RunControl
from mokoko.core.single_agent.interrupt import (
    INTERRUPTION_KEY,
    InterruptAnswer,
    InterruptionState,
)
from mokoko.core.single_agent.models import (
    AgentStreamEvent,
    AgentStreamEventType,
    AgentResult,
    AgentUsage,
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
            usage: Optional[AgentUsage] = None,
            run_id: str = "",
    ) -> Dict[str, Any]:
        return {
            "answer": answer,
            "stop_reason": stop_reason,
            "steps": steps,
            "session_id": session.get_session_id(),
            "tool_results": [result.to_dict() for result in tool_results],
            "run_id": run_id,
            "usage": usage.to_dict() if usage is not None else None,
        }

    @staticmethod
    def _raise_if_pending_interrupt(session: Session) -> None:
        """上一个中断还没恢复时，拒绝开始新一轮。

        中断现场里留着一条没有被 ``tool`` 消息回答的 assistant 消息，
        直接再跑会把非法序列发给模型（OpenAI 会返回 400）。
        """
        pending = session.get_state(INTERRUPTION_KEY)
        if not pending:
            return
        iteration = pending.get("iteration") if isinstance(pending, dict) else "?"
        raise RuntimeError(
            f"上一个中断还没有恢复（停在第 {iteration} 步）。"
            "请先调用 ReActAgent.resume() 恢复，或新建一个 Session。"
        )

    def _persist_interruption(
            self,
            session: Session,
            response: AssistantMessage,
            interrupt: ToolInterrupt,
            step: int,
            user_input: str,
            messages: List[BaseMessage],
            run_id: str = "",
    ) -> InterruptionState:
        """把现场写进 Session 并落一次 checkpoint；返回可读的状态对象。"""
        state = InterruptionState(
            ai_message=response,
            requests=list(interrupt.requests),
            iteration=step,
            original_query=str(user_input),
            run_id=run_id,
        )
        session.update_state({INTERRUPTION_KEY: state.to_dict()})
        session.set_messages(messages)
        # 中断也是一次"运行结束"：不落盘，进程一关就真的丢了。
        session.post_run()
        return state

    async def _react_loop(
            self,
            session: Session,
            messages: List[BaseMessage],
            *,
            first_step: int,
            tool_results: List[ToolResult],
            user_input: str,
            run_id: str,
            control: Optional[RunControl] = None,
    ) -> AgentResult:
        """从 ``first_step`` 开始跑 ReAct 循环。

        ``run()`` 从第 1 步开始，``resume()`` 从中断的下一步开始；两者共享
        同一段循环和同一个 ``max_steps`` 预算——恢复不会重置步数上限。
        """
        tools = self.tool_registry.convert_to_tool_info(exposure=ToolExposure.DIRECT)
        last_content = ""
        steps = max(0, first_step - 1)
        started = time.monotonic()
        usage = AgentUsage(run_id=run_id)

        for step in range(first_step, self.max_steps + 1):
            if control is not None and control.cancelled:
                session.set_messages(messages)
                session.post_run()
                return AgentResult(
                    answer=last_content,
                    messages=messages,
                    tool_results=tool_results,
                    steps=steps,
                    stop_reason="cancelled",
                    error=control.cancel_reason or "运行已取消",
                    session_id=session.get_session_id(),
                    session=session,
                    run_id=run_id,
                    usage=self._stamp_usage(usage, steps, started),
                )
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
                    run_id=run_id,
                    usage=self._stamp_usage(usage, steps, started),
                )

            usage.add_model_call(response)
            answer_text = response.content_text()
            last_content = answer_text or last_content
            messages.append(response)
            session.set_messages(messages)

            if control is not None and control.cancelled:
                # 模型已经答完，但取消发生在检查点之后：仍然按"取消"收尾。
                if response.tool_calls:
                    for call in self._normalize_calls(response, step):
                        messages.append(ToolMessage(
                            content="工具调用已取消（运行被中止）",
                            tool_call_id=call.id,
                        ))
                    session.set_messages(messages)
                session.post_run()
                return AgentResult(
                    answer=answer_text or last_content,
                    messages=messages,
                    tool_results=tool_results,
                    steps=step,
                    stop_reason="cancelled",
                    error=control.cancel_reason or "运行已取消",
                    session_id=session.get_session_id(),
                    session=session,
                    run_id=run_id,
                    usage=self._stamp_usage(usage, step, started),
                )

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
                    run_id=run_id,
                    usage=self._stamp_usage(usage, steps, started),
                )

            calls = self._normalize_calls(response, step)
            if control is not None and control.cancelled:
                # 模型已经发起调用但还没执行：补一条"已取消"的 tool 消息，
                # 否则历史里会留下没有回答的 tool_calls，下一轮发出去就是非法请求。
                for call in calls:
                    messages.append(ToolMessage(
                        content="工具调用已取消（运行被中止）",
                        tool_call_id=call.id,
                    ))
                session.set_messages(messages)
                session.post_run()
                return AgentResult(
                    answer=response.content_text() or last_content,
                    messages=messages,
                    tool_results=tool_results,
                    steps=step,
                    stop_reason="cancelled",
                    error=control.cancel_reason or "运行已取消",
                    session_id=session.get_session_id(),
                    session=session,
                    run_id=run_id,
                    usage=self._stamp_usage(usage, step, started),
                )
            try:
                results = await self.tool_executor.execute(calls, session=session)
            except ToolInterrupt as interrupt:
                # 暂停：整轮停下，一个工具结果都不落（同批并行的调用会被丢弃，
                # 见 ToolExecutor 的并发实现）。
                state = self._persist_interruption(
                    session, response, interrupt, step, user_input, messages,
                    run_id=run_id,
                )
                return AgentResult(
                    answer=response.content_text(),
                    messages=messages,
                    steps=step,
                    stop_reason="interrupted",
                    session_id=session.get_session_id(),
                    session=session,
                    interrupt=state,
                    run_id=run_id,
                    usage=self._stamp_usage(usage, step, started),
                )
            usage.add_tool_results(results)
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
            run_id=run_id,
            usage=self._stamp_usage(usage, steps, started),
        )

    @staticmethod
    def _stamp_usage(
            usage: AgentUsage,
            steps: int,
            started: float,
    ) -> AgentUsage:
        usage.steps = steps
        usage.elapsed_seconds = time.monotonic() - started
        return usage

    async def run(
            self,
            user_input: str,
            session: Optional[Session] = None,
            run_id: Optional[str] = None,
            control: Optional[RunControl] = None,
    ) -> AgentResult:
        """跑一轮 ReAct；传入同一个 Session 即可多轮对话。

        ``run_id`` 用于把这次运行的 trace/用量串起来；不传则自动生成。
        """
        session = self._ensure_session(session)
        self._raise_if_pending_interrupt(session)
        run_id = run_id or uuid.uuid4().hex[:12]
        session.pre_run()
        messages = self._prepare_messages(session, self.system_prompt)
        messages.append(UserMessage(content=str(user_input)))
        session.set_messages(messages)

        return await self._react_loop(
            session,
            messages,
            first_step=1,
            tool_results=[],
            user_input=str(user_input),
            run_id=run_id,
            control=control,
        )

    async def resume(
            self,
            session: Optional[Session],
            answers: Any,
            run_id: Optional[str] = None,
            control: Optional[RunControl] = None,
    ) -> AgentResult:
        """用人工答案继续上一次被中断的运行。

        ``answers`` 可以是 ``InterruptAnswer`` 列表，也可以是
        ``{tool_call_id: InterruptAnswer | bool}`` 映射。

        规则：

        - 批准的调用：发一次性通行证后真正执行；
        - 拒绝的调用：不执行，把 feedback 包成 ``ToolMessage`` 回给模型；
        - 没给答案的调用：按拒绝处理（fail closed）；
        - 答案里的 id 不属于本次中断：抛 ``ValueError``（防手滑）。
        """
        if session is None:
            raise ValueError("resume() 需要传入被中断的 Session")

        raw_state = session.get_state(INTERRUPTION_KEY)
        if not raw_state:
            raise RuntimeError("当前 Session 没有待恢复的中断")

        state = InterruptionState.from_dict(raw_state)
        # 默认沿用中断前的 run_id，跨进程恢复后 trace 也能拼在一起。
        run_id = run_id or state.run_id or uuid.uuid4().hex[:12]
        # 快照里的 tool_calls 是模型层对象，恢复时要换成执行器认识的类型。
        calls = self._normalize_calls(state.ai_message, state.iteration)
        answers_by_call = self._normalize_answers(answers, calls)

        # 先摘掉现场：恢复过程中如果再触发中断，会重新写入一份新的。
        session.update_state({INTERRUPTION_KEY: None})
        session.pre_run()

        messages = session.get_messages()
        last = messages[-1] if messages else None
        if (
                last is None
                or getattr(last, "role", "") != "assistant"
                or not getattr(last, "tool_calls", None)
        ):
            # 历史被外部改过（例如从快照恢复时只存了部分），补回那条 assistant。
            messages.append(state.ai_message)

        approved_calls = [
            call for call in calls
            if (answer := answers_by_call.get(call.id)) is not None and answer.approved
        ]

        # 通行证只对这些 call_id 生效，且取用即作废。
        grant_tool_calls(session, [call.id for call in approved_calls])
        # remember=True：本次批准升级成"这个工具以后都别再问"。
        for call in approved_calls:
            answer = answers_by_call.get(call.id)
            if answer is not None and answer.remember:
                remember_tool(session, call.name)
        results = (
            await self.tool_executor.execute(approved_calls, session=session)
            if approved_calls else []
        )
        results_by_call = {result.call_id: result for result in results}

        tool_results: List[ToolResult] = []
        for call in calls:
            result = results_by_call.get(call.id)
            if result is None:
                answer = answers_by_call.get(call.id)
                feedback = (
                    answer.feedback if answer is not None else ""
                ) or f"用户拒绝执行工具 {call.name}"
                result = ToolResult(
                    call_id=call.id,
                    name=call.name,
                    success=False,
                    content=feedback,
                    error=feedback,
                    attempts=0,
                )
            tool_results.append(result)
            messages.append(ToolMessage(
                content=result.content,
                tool_call_id=result.call_id,
            ))
        session.set_messages(messages)

        return await self._react_loop(
            session,
            messages,
            first_step=state.iteration + 1,
            tool_results=tool_results,
            user_input=state.original_query,
            run_id=run_id,
            control=control,
        )

    @staticmethod
    def _normalize_answers(
            answers: Any,
            calls: List[ToolCall],
    ) -> Dict[str, InterruptAnswer]:
        """把多种写法统一成 ``{tool_call_id: InterruptAnswer}``。"""
        items: List[InterruptAnswer] = []
        if isinstance(answers, Mapping):
            for call_id, value in answers.items():
                if isinstance(value, InterruptAnswer):
                    items.append(value)
                else:
                    items.append(InterruptAnswer(
                        tool_call_id=str(call_id),
                        approved=bool(value),
                    ))
        else:
            for item in answers or []:
                if isinstance(item, InterruptAnswer):
                    items.append(item)
                elif isinstance(item, Mapping):
                    items.append(InterruptAnswer.from_dict(dict(item)))
                else:
                    raise TypeError(
                        f"无法识别的答案类型：{type(item).__name__}"
                    )

        resolved = {item.tool_call_id: item for item in items}
        known = {str(call.id or "") for call in calls}
        unknown = set(resolved) - known
        if unknown:
            raise ValueError(
                f"答案里的 tool_call_id 不属于本次中断：{sorted(unknown)}"
            )
        return resolved

    async def stream(
            self,
            user_input: str,
            session: Optional[Session] = None,
            run_id: Optional[str] = None,
            control: Optional[RunControl] = None,
    ) -> AsyncIterator[AgentStreamEvent]:
        """流式执行一轮 ReAct，逐帧产出 AgentStreamEvent。

        事件类型：

        - ``llm.delta``：文本增量；
        - ``llm.reasoning``：推理内容增量；
        - ``tool.start``：开始执行某个工具；
        - ``tool.result``：工具结果；
        - ``interrupt``：工具调用需要人工确认，本轮暂停；
        - ``final``：本轮结束；
        - ``error``：模型错误。
        """
        session = self._ensure_session(session)
        self._raise_if_pending_interrupt(session)
        run_id = run_id or uuid.uuid4().hex[:12]
        started = time.monotonic()
        usage = AgentUsage(run_id=run_id)
        session.pre_run()
        messages = self._prepare_messages(session, self.system_prompt)
        messages.append(UserMessage(content=str(user_input)))
        session.set_messages(messages)

        tools = self.tool_registry.convert_to_tool_info(exposure=ToolExposure.DIRECT)
        tool_results: List[ToolResult] = []
        last_content = ""
        steps = 0

        for step in range(1, self.max_steps + 1):
            if control is not None and control.cancelled:
                session.set_messages(messages)
                session.post_run()
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=steps,
                    payload=self._final_payload(
                        last_content, "cancelled", steps, session, tool_results,
                        usage=self._stamp_usage(usage, steps, started),
                        run_id=run_id,
                    ),
                )
                return
            steps = step
            context_window = self.context_engine.build_window(messages, tools=tools)
            accumulator = StreamAccumulator()
            emitted_output = False
            overflow_retried = False
            stream_cancelled = False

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
                        if control is not None and control.cancelled:
                            # 长回答不必等整段输出完：chunk 粒度就能停。
                            stream_cancelled = True
                            break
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
                            "run_id": run_id,
                            "usage": self._stamp_usage(usage, step, started).to_dict(),
                        },
                    )
                    return

            if stream_cancelled:
                partial = accumulator.message().content_text()
                session.set_messages(messages)   # 半截回答不回写历史
                session.post_run()
                payload = self._final_payload(
                    partial or last_content, "cancelled", step, session,
                    tool_results,
                    usage=self._stamp_usage(usage, step, started),
                    run_id=run_id,
                )
                payload["error"] = control.cancel_reason or "运行已取消"
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=step,
                    payload=payload,
                )
                return

            response = accumulator.message()
            usage.add_model_call(response)
            answer_text = response.content_text()
            last_content = answer_text or last_content
            messages.append(response)
            session.set_messages(messages)

            if control is not None and control.cancelled:
                if response.tool_calls:
                    for call in self._normalize_calls(response, step):
                        messages.append(ToolMessage(
                            content="工具调用已取消（运行被中止）",
                            tool_call_id=call.id,
                        ))
                    session.set_messages(messages)
                session.post_run()
                payload = self._final_payload(
                    answer_text or last_content, "cancelled", step, session,
                    tool_results,
                    usage=self._stamp_usage(usage, step, started),
                    run_id=run_id,
                )
                payload["error"] = control.cancel_reason or "运行已取消"
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=step,
                    payload=payload,
                )
                return

            if not response.tool_calls:
                session.post_run()
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=step,
                    payload=self._final_payload(
                        answer_text, "final", step, session, tool_results,
                        usage=self._stamp_usage(usage, step, started),
                        run_id=run_id,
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

            if control is not None and control.cancelled:
                for call in calls:
                    messages.append(ToolMessage(
                        content="工具调用已取消（运行被中止）",
                        tool_call_id=call.id,
                    ))
                session.set_messages(messages)
                session.post_run()
                yield AgentStreamEvent(
                    type=AgentStreamEventType.FINAL,
                    index=step,
                    payload=self._final_payload(
                        response.content_text() or last_content,
                        "cancelled", step, session, tool_results,
                        usage=self._stamp_usage(usage, step, started),
                        run_id=run_id,
                    ),
                )
                return

            try:
                results = await self.tool_executor.execute(calls, session=session)
            except ToolInterrupt as interrupt:
                state = self._persist_interruption(
                    session, response, interrupt, step, user_input, messages,
                    run_id=run_id,
                )
                yield AgentStreamEvent(
                    type=AgentStreamEventType.INTERRUPT,
                    index=step,
                    payload={
                        "iteration": step,
                        "stop_reason": "interrupted",
                        "session_id": session.get_session_id(),
                        "requests": [request.to_dict() for request in state.requests],
                        "run_id": run_id,
                        "usage": self._stamp_usage(usage, step, started).to_dict(),
                    },
                )
                return
            usage.add_tool_results(results)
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
                usage=self._stamp_usage(usage, steps, started),
                run_id=run_id,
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
