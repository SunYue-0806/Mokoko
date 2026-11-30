# LLM 抽象层

覆盖 ReAct 循环需要的最小能力：消息、模型接口、非流式 `complete()`、
流式 `stream()`、一个 OpenAI 兼容客户端，以及用于测试的脚本化模型。

## 目录

```
llm/
├── models/              简单定义类（一个类一个文件）
│   ├── usage_metadata.py       UsageMetadata
│   ├── tool_call.py            ToolCall
│   ├── base_message.py         BaseMessage
│   ├── system_message.py       SystemMessage
│   ├── user_message.py         UserMessage
│   ├── assistant_message.py    AssistantMessage
│   ├── tool_message.py         ToolMessage
│   ├── llm_tool_call.py        LLMToolCall
│   ├── message.py              Message 工厂
│   ├── model_response.py       ModelResponse 别名
│   ├── tool_call_delta.py      ToolCallDelta
│   └── assistant_message_chunk.py  AssistantMessageChunk
├── schema.py            旧路径兼容层
├── model.py             Model 抽象
├── model_error.py       ModelError
├── openai_compatible_model.py  OpenAI 兼容客户端（SSE）
├── scripted_model.py    ScriptedModel
├── stream_accumulator.py  StreamAccumulator
└── __init__.py          统一导出
```

## 消息类型

| 类型 | 关键字段 |
| --- | --- |
| `SystemMessage` | `content` |
| `UserMessage` | `content`（支持字符串或分段列表） |
| `AssistantMessage` | `content`、`tool_calls`、`finish_reason`、`reasoning_content`、`usage_metadata` |
| `ToolMessage` | `content`、`tool_call_id` |
| `ToolCall` | `id`、`type`、`name`、`arguments`（JSON 字符串）、`index` |

说明：

- `AssistantMessage` 兼容 OpenAI 嵌套的 `{"function": {...}}` 工具调用格式，
  内部统一转成扁平 `ToolCall`；
- `content=None` 会归一化成 `""`；
- `to_dict()` 输出内部结构（含 metadata、finish_reason、usage 等）；
- `to_openai_dict()` 输出可直接放进 Chat Completions 请求的格式；
- `Message(role, content, **kwargs)` 是兼容工厂，会按 role 创建具体类型。

## 使用

真实模型（OpenAI、DeepSeek、vLLM、Ollama 等 OpenAI 兼容服务）：

```python
import asyncio

from mokoko.core.foundation.llm import OpenAICompatibleModel
from mokoko.harness import ReActAgent

model = OpenAICompatibleModel.from_env(
    model="deepseek-chat",
    # 也可以显式传：
    # api_key="...",
    # base_url="https://api.deepseek.com/v1",
    # temperature=0.2,
)

agent = ReActAgent(model, registry)
result = asyncio.run(agent.run("帮我看一下当前目录有哪些文件"))
print(result.answer)
```

环境变量：

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `OPENAI_API_KEY` | API Key | 空（本地服务可不填） |
| `OPENAI_BASE_URL` | 服务地址 | `https://api.openai.com/v1` |
| `OPENAI_MODEL` | 模型名 | `gpt-4o-mini` |

不联网调试：

```python
from mokoko.core.foundation.llm import AssistantMessage, ScriptedModel, ToolCall

model = ScriptedModel([
    AssistantMessage(tool_calls=[
        ToolCall(id="call_1", name="add", arguments='{"a": 1, "b": 2}'),
    ]),
    AssistantMessage(content="3"),
])
```

## 流式输出

```python
from mokoko.core.foundation.llm import StreamAccumulator

accumulator = StreamAccumulator()
async for chunk in model.stream(messages, tools=tools):
    if chunk.content:
        print(chunk.content, end="", flush=True)
    accumulator.add(chunk)

response = accumulator.message()
print(response.content_text())
print(response.tool_calls)
```

- `OpenAICompatibleModel.stream()` 读取 SSE：文本、reasoning、tool_call 分片、usage；
- `Model.stream()` 默认实现会先调用 `complete()`，再切分成 chunk，保证自定义模型也能流式消费；
- `StreamAccumulator` 负责把文本、reasoning 和 tool_call 分片合并成 `AssistantMessage`。

## 请求格式

客户端会向 `{base_url}/chat/completions` 发送：

```json
{
  "model": "gpt-4o-mini",
  "messages": [...],
  "tools": [{"type": "function", "function": {"name": "...", "description": "...", "parameters": {...}}}],
  "tool_choice": "auto"
}
```

非流式读取 `choices[0].message`；流式读取 `choices[0].delta`。

## 当前限制

- `complete()` 非流式；`stream()` 支持 OpenAI 风格 SSE；
- 不内置重试、代理、连接池；
- 只支持 Chat Completions 协议；
- 多模态 `content` 只在消息层透传，流式客户端主要处理文本/工具调用；
- SSE 的 `stream_options.include_usage` 默认不发送，可通过构造函数开启。

需要更完整的厂商能力时，可以新增 `Model` 子类，或者换用官方 SDK。
