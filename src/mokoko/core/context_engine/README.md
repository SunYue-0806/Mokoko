# context_engine

上下文运行时：窗口裁剪、处理器管道、压缩/溢出恢复、offload、用量报告和
Context 池。

## 目录结构

```
context_engine/
├── config/          配置
├── token/           token 计数
├── models/          ContextStats / ContextWindow / Usage / ProcessorContext
├── window/           旧路径兼容层
├── usage/            旧路径兼容层
├── content/         内容清洗
├── processor/       处理器与压缩器
├── offload/         offload 存储
├── context/         SessionModelContext
├── compression/     压缩策略与溢出识别
├── debug/           调试日志
└── context_engine.py ContextEngine
```

每个目录是一个独立子功能，根 `__init__.py` 只负责统一导出。

## 快速使用

```python
from mokoko.core.context_engine import ContextEngine, ContextEngineConfig

engine = ContextEngine(ContextEngineConfig(
    default_window_round_num=10,
    max_tokens=16000,
    tool_result_max_chars=4000,
))
window = engine.build_window(messages, tools=tool_specs)
messages_for_model = window.get_messages()
tools_for_model = window.get_tools()
print(window.statistic)
print(window.usage)
```

## 配置

| 字段 | 默认 | 作用 |
| --- | --- | --- |
| `default_window_round_num` | 10 | 保留最近多少轮 |
| `default_window_message_num` | None | 保留最近多少条消息 |
| `max_context_message_num` | None | 消息数硬上限 |
| `max_tokens` | None | 估算 token 上限 |
| `tokenizer` | `char` | char / string / tiktoken（可选） |
| `chars_per_token` | 4 | ASCII 字符/token 估算比例 |
| `model_name` | None | tiktoken 选模型用 |
| `context_window_tokens` | None | 用量报告里的窗口大小 |
| `tool_result_max_chars` | 4000 | 单条工具结果基础截断 |
| `tool_result_budget_tokens` | None | 工具结果总 token 预算 |
| `recent_tool_result_num` | None | 只保留最近 N 条工具结果 |
| `micro_compact_max_chars` | 0 | 单条消息微压缩阈值 |
| `compression_strategy` | none | truncate / summarize / drop_tool_results |
| `compression_keep_recent_rounds` | 2 | 压缩后保留轮数 |
| `enable_offload` | False | 开启工具结果文件落盘 |
| `offload_dir` | None | offload 目录 |
| `offload_min_chars` | 2000 | 触发 offload 的长度 |
| `enable_reload` | False | 预留开关 |
| `processors` | [] | 额外处理器 `[(name, config), ...]` |
| `enable_context_debug` | False | 写入 context_debug.jsonl |

## 构建流程

`ContextEngine.build_window()` 的实现链路：

1. **清洗**：`content/sanitize.py` 复制并去掉控制字符；
2. **拆分**：`engine/context_engine.py::_base_trim()` 把 system 和对话分开；
3. **基础裁剪**：
   - 单条工具结果先按 `tool_result_max_chars` 截断；
   - 按 `user` 切分轮次，工具调用/结果不拆开；
   - 按轮数、消息数、token 上限从最旧一轮删除；
4. **处理器**：`processor/processors.py` 对对话消息依次处理；
   - 返回的 `SystemMessage`（例如摘要）会被提升到 system 区；
5. **mutator**：`register_window_mutator()` 注册的同步函数做最后修改；
6. **统计**：`window/window.py` 计算 `ContextStats`；
   `usage/report.py` 计算 `ContextUsageReport`；
7. **调试**：开启后由 `debug/writer.py` 追加 JSONL。

压缩链路：

- `compression/strategy.py::compress_messages()`：truncate / summarize / drop_tool_results；
- `compression/strategy.py::build_compressed_messages()`：模型溢出时保留最近轮次并截断工具结果；
- `compression/overflow.py::is_context_overflow_error()`：识别 context overflow；
- `ContextEngine.recover_from_model_exception()`：压缩一次并返回是否恢复成功。

Context 状态链路：

- `context/session_context.py` 保存消息和最近窗口；
- `ContextEngine.create_context()` 从 Context 池或 Session state 恢复；
- `ContextEngine.save_contexts()` 把状态写回 `session.state["context"]`。

## 处理器

| 类型 | 类 | 作用 |
| --- | --- | --- |
| 预算 | `ToolResultBudgetProcessor` | 按 token 或字符控制工具结果 |
| 窗口 | `ToolResultWindowProcessor` | 只保留最近 N 条工具结果 |
| 微压缩 | `MicroCompactProcessor` | 截断过长消息 |
| offload | `MessageOffloader` | 大工具结果写文件，保留头尾 + 路径 |
| 摘要 | `MessageSummaryOffloader` | 较早轮次摘要进 system |
| 压缩 | `DialogueCompressor` | 多轮对话压缩成摘要 |
| 当前轮 | `CurrentRoundCompressor` | 当前轮只保留最近工具结果 |
| 轮级 | `RoundLevelCompressor` | 完整轮次摘要 |
| 全量 | `FullCompactProcessor` | 全部上下文压缩成摘要 |

```python
from mokoko.core.context_engine import (
    ContextEngine, ContextEngineConfig, DialogueCompressor,
)

engine = ContextEngine(
    ContextEngineConfig(default_window_round_num=10),
    processors=[DialogueCompressor(keep_recent_rounds=2)],
)
```

处理器是同步的；需要 LLM 摘要时传入同步的 `summarizer` 回调。

## 压缩与溢出恢复

```python
# 主动压缩
await engine.compress_context("main", session=session)

# 模型报 context overflow 后恢复
recovered = await engine.recover_from_model_exception(
    context_id="main",
    session=session,
    exception=exc,
)

# 直接构建一个更小的窗口
window = engine.build_compressed_window(messages, tools=tool_specs)
```

`compression_strategy`：

- `truncate`：只保留最近 N 轮；
- `summarize`：旧轮次摘要成 system 消息；
- `drop_tool_results`：旧轮次的工具结果替换成占位；
- `none`：不压缩。

`ReActAgent` 已内置“溢出 → `build_compressed_window` → 重试一次”。

## Context 池与状态

```python
context = engine.create_context("main", session=session)
context.add_messages([...])
window = context.get_context_window(tools=tool_specs)

await engine.save_contexts(session)          # 写入 session state["context"]
restored_engine = ContextEngine()
restored = restored_engine.create_context("main", session=session)
```

其他方法：

- `get_context()` / `get_or_create_context()`
- `list_context_ids(session_id)`
- `clear_context(context_id=None, session_id=None)`
- `SessionModelContext.save_state()` / `load_state()`
- `detect_context_window_change(new_window)`

## offload / reload

```python
engine = ContextEngine(ContextEngineConfig(
    enable_offload=True,
    offload_dir=".mokoko/offload",
    offload_min_chars=4000,
))

content = engine.reload(handle)   # 按 handle / 文件名 / 路径取回
```

## 统计与用量

`ContextWindow.statistic`：

| 字段 | 说明 |
| --- | --- |
| `message_count` | 窗口消息数 |
| `estimated_tokens` | 总估算 token |
| `system_tokens` | system 消息 |
| `history_tokens` | 非工具消息 |
| `context_tokens` | history + 工具结果 |
| `tool_tokens` | 工具描述 + 工具结果 |
| `tool_result_tokens` | 工具结果子集 |
| `dropped_messages` | 被裁掉的消息数 |
| `truncated_tool_results` | 被截断的工具结果数 |
| `offloaded_messages` | 被 offload 的消息数 |
| `compressed_messages` | 被压缩/摘要的消息数 |

`ContextWindow.usage` 是 `ContextUsageReport`，包含按类别拆分的 token 和
`context_window_tokens` 利用率。

## token 计数

| 计数器 | 说明 |
| --- | --- |
| `CharTokenCounter` | ASCII 按 chars_per_token，中日韩字符按 1 token |
| `StringLengthCounter` | 按字符长度 |
| `TiktokenCounter` | 需要安装 tiktoken |
| `select_token_counter()` | 按配置选择，失败回退字符估算 |

## 窗口 mutator

```python
engine.register_window_mutator(lambda context, window: window)
engine.clear_window_mutators()
```

## 当前不做

- KV cache 亲和/释放；
- memory scope / session memory manager；
- 异步处理器和异步 summarizer；
- 自动 reload hint；
- 精确 usage/KV cache 聚合。

这些可以在现有接口上继续扩展。
