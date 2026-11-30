# session

最小会话容器：保存多轮消息、状态和环境变量，供 `ReActAgent` 使用。

## 使用

```python
from mokoko.core.session import Session

session = Session()
first = await agent.run("第一轮", session=session)
second = await agent.run("第二轮", session=session)

print(session.get_messages())   # 完整历史
print(session.get_state("key"))
print(session.get_env("tenant"))
```

`ReActAgent.run` 不传 `session` 时会自动创建一个；`ReActResult.session`
返回本次使用的 Session，`session_id` 也会写入结果。

## 主要方法

| 方法 | 作用 |
| --- | --- |
| `get_messages(size=None)` | 取消息历史 |
| `set_messages(...)` / `add_messages(...)` | 覆盖/追加消息 |
| `clear_messages()` | 清空消息 |
| `update_state(...)` / `get_state(key=None)` | 键值状态 |
| `update_env(...)` / `get_env(...)` | 环境变量 |
| `to_dict()` / `from_dict()` | JSON 结构互转 |
| `save(path)` / `load(path)` | 保存/读取 JSON 文件 |

## SessionStore

```python
from mokoko.core.session import SessionStore

store = SessionStore()
session = store.get_or_create("conversation-1")
```

## Checkpointer

`ReActAgent(checkpointer=...)` 会在每轮结束时自动 commit；
也可以手动 `session.commit()`。

```python
from mokoko.core.session import InMemoryCheckpointer, JsonFileCheckpointer

checkpointer = InMemoryCheckpointer()
session = create_agent_session("s1", checkpointer=checkpointer)
session.add_messages(...)
session.commit()          # 保存快照

loaded = checkpointer.load("s1")
```

| Checkpointer | 说明 |
| --- | --- |
| `InMemoryCheckpointer` | 进程内保存快照 |
| `JsonFileCheckpointer(directory)` | 每个 Session 一个 JSON 文件 |
| `NoopCheckpointer` | 不保存，用于测试 |

`ReActAgent(checkpointer=...)` 会自动把本轮结束时的 Session 提交到 checkpointer。

## 生命周期

- `pre_run()`：运行前钩子（当前只返回自身）；
- `post_run()`：提交一次 checkpoint；
- `commit()`：立即保存快照。

## 当前会话

```python
from mokoko.core.session import use_session, get_current_session

with use_session(session):
    assert get_current_session() is session
```

## 不做

流式 writer、KV cache、tracer、HITL interaction、workflow/agent-team session。
