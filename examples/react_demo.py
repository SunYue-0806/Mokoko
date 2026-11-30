# -*- coding: UTF-8 -*-
"""无需 API key 的 ReAct 演示：用 ScriptedModel 模拟两次模型响应。

运行：

    .venv/bin/python examples/react_demo.py
"""

import asyncio

from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall
from mokoko.core.foundation.tool import ToolRegistry, tool
from mokoko.harness import ReActAgent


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

    # 第一次模型响应：决定调用 add；第二次：看到工具结果后给出最终答案。
    model = ScriptedModel([
        AssistantMessage(tool_calls=[
            ToolCall(id="call_1", name="add", arguments='{"a": 2, "b": 3}'),
        ]),
        AssistantMessage(content="2 + 3 = 5"),
    ])

    agent = ReActAgent(model, registry)
    result = await agent.run("帮我算一下 2 + 3")

    print("最终回答：", result.answer)
    print("步数：", result.steps, "停止原因：", result.stop_reason)
    print("工具结果：", [item.to_dict() for item in result.tool_results])
    print("消息轨迹：")
    for message in result.messages:
        tool_names = [call.name for call in getattr(message, "tool_calls", None) or []]
        print(f"  {message.role}: {message.content!r} {tool_names}")


if __name__ == "__main__":
    asyncio.run(main())
