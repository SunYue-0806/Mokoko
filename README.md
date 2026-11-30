# Mokoko

从零搭建的最小 Agent 框架：工具系统 + OpenAI 兼容模型 + ReAct 循环。

## 目录

```
src/mokoko/
├── core/foundation/tool/     工具定义、注册表、执行器、Schema
├── core/foundation/llm/      消息、模型抽象、OpenAI 兼容客户端
├── core/context_engine/      窗口、处理器、压缩、offload、用量
├── core/session/             多轮消息、状态、checkpointer
├── core/single_agent/        ReActAgent + 流式事件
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
# 默认只读：文件读取 + web fetch
.venv/bin/python src/main.py

# 调试模式：详细日志 + 异常栈
.venv/bin/python src/main.py --debug

# 显式开放写文件和 shell（谨慎使用）
.venv/bin/python src/main.py --allow-write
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

环境变量：`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。

会话持久化：

```python
from mokoko.core.session import InMemoryCheckpointer

checkpointer = InMemoryCheckpointer()
agent = ReActAgent(model, registry, checkpointer=checkpointer)
result = asyncio.run(agent.run("第一轮"))
session = checkpointer.load(result.session_id)   # 从快照继续
```

上下文溢出时会自动压缩窗口并重试一次；Session 消息和 state 会随 checkpointer 保存（Context 池状态需要显式调用 `save_contexts()`）。

## 测试

目前 108 个测试，使用标准库 `unittest`，不额外依赖 pytest：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

如果之后安装了 pytest，也可以直接运行 `pytest tests`。

## 依赖

运行时仅依赖 `pydantic`；模型和 web 请求使用标准库。
