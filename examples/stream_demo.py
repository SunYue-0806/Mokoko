# -*- coding: UTF-8 -*-
"""流式输出演示：模型文本增量 + 工具调用事件。"""

import asyncio

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolRegistry, tool
from mokoko.core.single_agent import ReActAgent


@tool
def add(a: int, b: int) -> int:
    """两数相加。

    Args:
        a: 第一个加数。
        b: 第二个加数。
    """
    return a + b


async def main() -> None:
    registry = ToolRegistry()
    registry.register(add)

    # 第一轮请求工具，第二轮给出最终回答；不需要 API key。
    model = ScriptedModel([
        AssistantMessage(tool_calls=[
            ToolCall(id="call_1", name="add", arguments='{"a": 2, "b": 3}'),
        ]),
        AssistantMessage(content="2 + 3 = 5，计算完成。"),
    ])
    agent = ReActAgent(model, registry)

    async for event in agent.stream("帮我算一下 2 + 3"):
        if event.type == "llm.delta":
            print(event.payload["content"], end="", flush=True)
        elif event.type == "tool.start":
            print(f"\n[工具开始] {event.payload['name']}({event.payload['arguments']})")
        elif event.type == "tool.result":
            print(f"[工具结果] {event.payload['content']}")
        elif event.type == "final":
            print(f"\n[最终回答] {event.payload['answer']}")
            print(f"[步数] {event.payload['steps']}")
        elif event.type == "error":
            print(f"\n[错误] {event.payload['message']}")


if __name__ == "__main__":
    asyncio.run(main())
