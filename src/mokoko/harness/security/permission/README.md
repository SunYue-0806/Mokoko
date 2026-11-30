# 权限策略与审批

`harness/security/permission` 是产品级权限层；通用 `ToolHook` 仍在
`core/foundation/tool/tool_hook.py` 和 `core/foundation/tool/models/tool_hook_context.py`。

## 目录

```
permission/
├── models/
│   ├── permission_decision.py    PermissionDecision
│   ├── permission_result.py      PermissionResult
│   ├── approval_request.py       ApprovalRequest
│   └── approval_response.py      ApprovalResponse
├── permission_engine.py      PermissionEngine：纯判定
├── permission_hook.py        PermissionHook
└── tool_permission_hook.py   ToolPermissionHook
```

## PermissionEngine

```python
from mokoko.harness.security.permission import (
    PermissionDecision, PermissionEngine,
)

engine = PermissionEngine({
    "read_file": PermissionDecision.ALLOW,
    "write_file": PermissionDecision.ASK,
    "bash": PermissionDecision.ASK,
})
```

- 默认决策是 `ASK`（fail closed）；
- 支持 `"*"` 通配；
- 规则值可以是 `PermissionDecision`、字符串或 `callable(tool_name, args)`；
- Engine 不做 I/O、不读 Session、不弹窗。

## ToolPermissionHook

```python
from mokoko.harness.security.permission import (
    ApprovalResponse, ToolPermissionHook,
)

async def approve(request):
    print(request.tool_name, request.arguments)
    return ApprovalResponse(approved=True, remember=True)

agent = ReActAgent(
    model,
    registry,
    tool_hooks=[ToolPermissionHook(engine, approve)],
)
```

行为：

| 决策 | 行为 |
| --- | --- |
| `ALLOW` | 直接执行 |
| `DENY` | 不执行，返回失败 `ToolMessage` |
| `ASK` | 查 Session auto-confirm；没有则调用审批回调 |

- `ApprovalResponse(approved=False)`：拒绝并返回 feedback；
- `approved=True, remember=True`：写入当前 Session 的
  `permission_auto_confirm`，后续同名工具不再询问；
- 没有审批回调：ASK 按拒绝处理，不会静默放行。

## 当前边界

- 只做进程内审批回调；
- 没有跨进程的 durable interrupt/resume；
- 没有永久规则写盘；
- 没有文件/网络/shell 多层 guard；
- 这些等实际需要再往 `harness/security` 扩展。
