# Mokoko

从零搭建的最小 Agent 框架：工具系统 + OpenAI 兼容模型 + ReAct 循环。

## 目录

```
src/mokoko/
├── core/foundation/tool/     工具定义、注册表、执行器、Schema
├── core/foundation/llm/      消息、模型抽象、OpenAI 兼容客户端
├── core/context_engine/      窗口、处理器、压缩、offload、用量
├── core/session/             多轮消息、状态、checkpointer
├── core/runner/              AgentRunner：会话管理、同会话串行、取消
├── core/single_agent/        ReActAgent + 流式事件 + 中断恢复 + trace
├── harness/security/permission/  权限策略、审批、权限 Hook
└── harness/tools/            文件、命令行、web 工具
tests/                        标准库 unittest 测试
examples/                     可运行示例
```

## 快速开始

```bash
# 零配置演示（ScriptedModel，不需要 API key）
.venv/bin/python examples/react_demo.py
```

## 命令行交互

```bash
# 装好的命令（uv sync 后可用）
.venv/bin/mokoko

# 不装也能跑
.venv/bin/python -m mokoko.cli

# 兼容旧入口（内部转发到 mokoko.cli:main）
.venv/bin/python src/main.py
```

常用参数：

```bash
# 调试模式：详细日志 + 异常栈
.venv/bin/mokoko --debug

# 显式开放写文件和 shell（谨慎使用）
.venv/bin/mokoko --allow-write

# 审批模式：写文件和命令执行前先问你（y / n / a，a 表示以后都允许）
.venv/bin/mokoko --hitl

# 指定工作目录 / 模型 / 步数
.venv/bin/mokoko --workspace ~/repo --model deepseek-chat --max-steps 12

# 会话落盘（退出后还能接着聊）
.venv/bin/mokoko --store .mokoko/sessions
# 恢复指定会话
.venv/bin/mokoko --store .mokoko/sessions --session <session_id>
```

启动时会创建 `ReActAgent` 和 Session，进入交互模式：

```text
你> 看一下 README.md 的结构
Mokoko> ...
```

命令：

| 命令 | 作用 |
| --- | --- |
| `/help` | 查看帮助 |
| `/new` | 新建会话 |
| `/clear` | 清空当前会话历史 |
| `/exit` | 退出 |

模型配置从 `DEEPSEEK_API_KEY` 或 DSH 的
`~/.dsh/.credentials.yaml` refs 读取，默认 `deepseek-chat`。

真实模型：

```python
import asyncio

from mokoko.core.foundation.llm import OpenAICompatibleModel
from mokoko.core.foundation.tool import ToolRegistry
from mokoko.core.single_agent import ReActAgent
from mokoko.harness.tools import create_file_tools

registry = ToolRegistry()
registry.register_all(*create_file_tools(base_dir="."))

model = OpenAICompatibleModel.from_env(model="deepseek-chat")
agent = ReActAgent(model, registry)
result = asyncio.run(agent.run("看一下 README.md"))
print(result.answer)
```

多轮对话：

```python
from mokoko.core.session import Session

session = Session()
first = asyncio.run(agent.run("第一轮", session=session))
second = asyncio.run(agent.run("第二轮", session=session))
```

流式输出：

```python
async def main():
    async for event in agent.stream("看一下 README.md"):
        if event.type == "llm.delta":
            print(event.payload["content"], end="", flush=True)
        elif event.type == "tool.start":
            print(f"\n调用工具：{event.payload['name']}")
        elif event.type == "final":
            print(f"\n最终回答：{event.payload['answer']}")

asyncio.run(main())
```

工具权限 Hook：

```python
from mokoko.harness.security.permission import PermissionHook

agent = ReActAgent(
    model,
    registry,
    tool_hooks=[PermissionHook(deny_tools={"bash", "write_file"})],
)
```

被拒绝的工具不会执行，拒绝结果会作为 `ToolMessage` 返回给模型。

需要 ASK 审批时，用 `PermissionEngine` + `ToolPermissionHook`：

```python
from mokoko.harness.security.permission import (
    ApprovalResponse, PermissionDecision, PermissionEngine, ToolPermissionHook,
)

engine = PermissionEngine({
    "read_file": PermissionDecision.ALLOW,
    "write_file": PermissionDecision.ASK,
    "bash": PermissionDecision.ASK,
})

async def approve(request):
    return ApprovalResponse(approved=True, remember=False)

agent = ReActAgent(
    model,
    registry,
    tool_hooks=[ToolPermissionHook(engine, approve)],
)
```

审批通过后可以只在当前 Session 记住；没有审批回调时 ASK 工具会按拒绝处理。

### 中断与恢复（HITL）

`ToolPermissionHook(interrupt_on_ask=True)` 把 ASK 从「当场问」换成「暂停」：
`run()` 返回 `stop_reason="interrupted"`，现场写进 `session.state`，
之后用 `resume()` 批准/拒绝再继续跑。

```python
from mokoko.core.session import JsonFileCheckpointer
from mokoko.core.single_agent import InterruptAnswer

hook = ToolPermissionHook(engine, interrupt_on_ask=True)
agent = ReActAgent(model, registry, tool_hooks=[hook])
session = create_agent_session(checkpointer=JsonFileCheckpointer(".sessions"))

result = asyncio.run(agent.run("改一下 README", session=session))
if result.stop_reason == "interrupted":
    request = result.interrupt.requests[0]
    print(request.tool_name, request.arguments)

    final = asyncio.run(agent.resume(session, [InterruptAnswer(
        tool_call_id=request.tool_call_id,
        approved=True,
        remember=False,      # True：以后同名工具不再问
    )]))
    print(final.answer)
```

规则：

- 批准 → 发一张一次性通行证（绑定 `tool_call_id`）后真正执行；
- 拒绝 → 不执行，feedback 作为 `ToolMessage` 回给模型；
- 没给答案 → 按拒绝处理（fail closed）；
- 有未恢复的中断时再 `run()` → `RuntimeError`（避免把非法消息序列发给模型）。

`interrupt_on_ask` 默认 `False`，旧行为（ASK 直接拒绝）保持不变。

跨进程演示（进程 A 中断退出，进程 B 恢复）：

```bash
.venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo
.venv/bin/python examples/resume_demo.py --workspace /tmp/hitl-demo --resume
```

环境变量：`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。

会话持久化（`Session` 是纯 JSON 状态，`Checkpointer` 决定存哪）：

```python
from mokoko.core.session import InMemoryCheckpointer, JsonFileCheckpointer

checkpointer = JsonFileCheckpointer(".mokoko/sessions")
agent = ReActAgent(model, registry, checkpointer=checkpointer)
result = asyncio.run(agent.run("第一轮"))
session = checkpointer.load(result.session_id)   # 换进程也能恢复
```

| Checkpointer | 生命周期 | 用途 |
| --- | --- | --- |
| `NoopCheckpointer` | 不保存 | 测试 |
| `InMemoryCheckpointer` | 进程内 | CLI 默认，退出即丢 |
| `JsonFileCheckpointer(dir)` | 落盘（一会话一文件） | `--store dir` / 跨进程恢复 |

上下文溢出时会自动压缩窗口并重试一次；Session 消息和 state 会随 checkpointer 保存（Context 池状态需要显式调用 `save_contexts()`）。

## 观测与成本

每次运行有一个 `run_id`，`AgentResult.usage` 汇总 token 和调用次数：

```python
result = asyncio.run(agent.run("看一下 README.md"))
print(result.run_id)            # '840801f899e3'
print(result.usage.to_dict())
# {'prompt_tokens': 2142, 'completion_tokens': 93, 'total_tokens': 2235,
#  'llm_calls': 1, 'tool_calls': 1, 'failed_tool_calls': 0,
#  'tool_failure_rate': 0.0, 'steps': 2, 'elapsed_seconds': 1.2}
```

`run_id` 会存进中断现场，`resume()` 默认沿用，所以一次任务跨进程的 trace 能拼在一起。

事件分两类：

| 类别 | 事件 | 用途 |
| --- | --- | --- |
| `output` | `llm.delta` / `final` / `interrupt` / `error` / `resume.result` | 给用户看 |
| `trace` | `llm.reasoning` / `tool.start` / `tool.result` | 给排查与评测看 |

把事件写成 JSONL（每行带 `ts` / `run_id` / `category`）：

```bash
.venv/bin/mokoko --trace .mokoko/trace.jsonl
```

程序里直接用：

```python
from mokoko.core.single_agent.trace import JsonlTraceWriter

with JsonlTraceWriter("trace.jsonl", run_id="r1") as writer:
    async for event in agent.stream("看一下 README.md", run_id="r1"):
        writer.write(event)
```

## Runner

`AgentRunner` 把「建会话 → 跑 Agent → 落盘」收成一个对象，并处理两个使用侧问题：

```python
from mokoko.core.runner import AgentRunner, SessionBusyError

runner = AgentRunner(agent)              # 复用 agent.checkpointer
session = runner.create_session()        # 或 runner.load_session("s1")

result = await runner.run("第一轮", session=session)
async for event in runner.stream("第二轮", session=session):
    ...

runner.cancel(session.get_session_id())   # 协作式取消
```

- 同一个 Session 的并发调用默认串行；`wait=False` 时立刻抛 `SessionBusyError`；
- 不同 Session 之间真并发；
- `cancel()` 不硬杀协程：Agent 在每步开始前、执行工具前检查标志，返回
  `stop_reason="cancelled"`，并给没执行的工具补一条「已取消」的 `ToolMessage`，
  保证历史自洽、下一轮能直接继续。

## 测试

目前 169 个测试，使用标准库 `unittest`，不额外依赖 pytest：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

如果之后安装了 pytest，也可以直接运行 `pytest tests`。

## 依赖

运行时仅依赖 `pydantic`；模型和 web 请求使用标准库。
