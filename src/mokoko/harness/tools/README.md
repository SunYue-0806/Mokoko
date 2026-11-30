# harness/tools

harness 层的内置工具。按能力分目录：`file/`、`shell/`、`web/`，
**一个工具一个文件**（统一 `*_tool.py` 后缀），公共逻辑放在各包的
`*_utils.py` / `base.py` 中。

## 目录结构

```
tools/
├── __init__.py              对外统一导出
├── README.md
├── file/
│   ├── __init__.py          包内导出 + create_file_tools / 读写工厂
│   ├── file_utils.py        FileUtils：路径解析、目录遍历、文本读取、glob 匹配
│   ├── base.py              FileTool：卡片工厂、失败结果、异步外壳
│   ├── read_tracker.py      ReadTracker：已读区间、内容快照、过期检测
│   ├── read_file_tool.py    read_file
│   ├── list_dir_tool.py     list_dir
│   ├── glob_tool.py         glob
│   ├── grep_tool.py         grep
│   ├── write_file_tool.py   write_file
│   └── edit_file_tool.py    edit_file
├── shell/
│   ├── __init__.py          包内导出 + create_shell_tools
│   ├── shell_utils.py       ShellUtils：危险命令、超时、截断、杀进程组
│   └── bash_tool.py         bash
├── web/
│   ├── __init__.py          包内导出 + create_web_tools
│   ├── web_utils.py         WebUtils：URL 校验、HTTP 抓取、HTML 转正文
│   └── fetch_webpage_tool.py  fetch_webpage
```

写操作的安全检查由 `file/read_tracker.py` 提供，和文件工具放在一起，
不单独占用一个 security 目录。

## 工具一览

| 工具 | 入参 | 作用 |
| --- | --- | --- |
| `read_file` | `file_path`、`offset`、`limit` | 按行号读取文本文件 |
| `list_dir` | `path`、`show_hidden` | 列出目录内容 |
| `glob` | `pattern`、`path` | 按 glob 模式查找文件 |
| `grep` | `pattern`、`path`、`glob`、`output_mode` 等 | 按正则搜索文件内容 |
| `write_file` | `file_path`、`content` | 创建或覆盖文件，自动建父目录 |
| `edit_file` | `file_path`、`old_string`、`new_string`、`replace_all` | 精确替换文件内容 |
| `bash` | `command`、`timeout`、`workdir`、`max_output_chars` | 执行 shell 命令 |
| `fetch_webpage` | `url`、`timeout`、`max_chars` | 抓取网页并转成文本 |

## 公共能力放在哪

**文件工具（`file/`）**

- `FileUtils`：`resolve()` 路径越界保护、`display()`、`iter_files()`、
  `read_text_lines()`、`match_glob()`，以及大小/结果数常量；
- `FileTool`：统一 `invoke`（`asyncio.to_thread`）、异常兜底、默认 `stream`，
  并提供 `build_file_card()` 和 `failure()`。

**命令行工具（`shell/`）**

- `ShellUtils`：`resolve_workdir()`、`check_command()`、`resolve_timeout()`、
  `resolve_max_output()`、`truncate()`、`terminate()`。

**web 工具（`web/`）**

- `WebUtils`：`validate_url()`、`check_domain()`、`fetch()`、
  `html_to_text()`、`truncate()`，以及超时/字符数归一化。

## 使用

```python
import asyncio

from mokoko.core.foundation.tool import ToolCall, ToolExecutor, ToolRegistry
from mokoko.harness import ReadTracker
from mokoko.harness import (
  create_file_tools,
  create_shell_tools,
  create_web_tools,
)

tracker = ReadTracker()
registry = ToolRegistry()
registry.register_all(*create_file_tools(base_dir=".", read_tracker=tracker))
registry.register_all(*create_shell_tools(base_dir="."))
registry.register_all(*create_web_tools(allowed_domains=None))

executor = ToolExecutor(registry, default_timeout=300, max_retries=1)
results = asyncio.run(executor.execute([
  ToolCall(id="1", name="read_file", arguments={"file_path": "README.md"}),
  ToolCall(id="2", name="bash", arguments={"command": "echo hello"}),
]))
for result in results:
  print(result.name, result.success, result.content)
```

## 安全护栏

**写操作前必须先读**

`ReadTracker` 为每个文件记录三样东西：

- `read_ranges`：已读行区间（1-indexed、自动合并），支持分段读大文件；
- `content`：读取时的全文快照；
- `mtime_ns` / `size_bytes`：读取时的修改时间和大小。

具体规则：

- `edit_file` 要求至少读过一次；替换前会重新读取当前内容再匹配 `old_string`，
  所以分段读也可以编辑；
- `write_file` 是整文件覆盖，要求已读区间覆盖全文；只读了一部分时，
  会提示"已读 N/M 行"和继续读取的 `offset`；
- 文件在读取后被外部修改（mtime/size 变化且内容快照对不上），
  已读状态作废，必须重新 `read_file`，避免覆盖别人刚改的内容；
- 新建文件不需要先读；写入/修改成功后会把状态重置为"全文已读"，
  后续可以直接继续改；
- 默认所有文件工具共享一个全局 tracker，也可以自建实例传给
  `create_file_tools`，为不同 session / agent 隔离状态；
- 已知限制：通过 `bash` 修改文件不会被跟踪；不过 `write_file` / `edit_file`
  写入前的 mtime/size + 内容快照校验能拦住大部分"读完又被改"的情况。

**命令允许列表**

- `BashTool(allow_commands=[...])` / `create_shell_tools(allow_commands=[...])`
  可以只放行指定命令；
- 管道和 `;`、`&&`、`||` 拆开的每一段都会检查首个命令名；
- 会跳过 `FOO=bar` 这类环境变量前缀和 `sudo`；
- `extra_deny_patterns` 可以追加自定义正则拒绝规则。

**域名策略**

- `create_web_tools(allowed_domains=[...])` 限制可抓取的域名（含子域名）。

## 批量执行（ToolExecutor）

```python
from mokoko.core.foundation.tool import ToolCall, ToolExecutor

executor = ToolExecutor(registry, default_timeout=300, max_retries=1, max_concurrency=4)
results = await executor.execute([
    ToolCall(id="1", name="read_file", arguments={"file_path": "a.py"}),
    ToolCall(id="2", name="grep", arguments={"pattern": "TODO"}),
])
```

调度规则：

- 结果顺序与输入顺序一致；
- 连续的 `parallel_safe` 调用并发执行；遇到非并发工具时先等前一批结束，
  让它当屏障，再继续后面的并发批次；
- 同一文件的 `read_file` / `write_file` / `edit_file` 按路径分 lane 串行，
  不同文件之间并发，避免同文件读写乱序；
- 超时预算：`ToolCard.properties["resilience"]["timeout_s"]` → 
  工具 `get_call_timeout()`；声明为 `None`/非正数时用硬上限兜底；
- 只有 `idempotent` 工具、且异常是传输/超时类时才重试；
  参数错误、权限错误、业务失败不重试；默认最多 3 次尝试；
- 模型给的参数是 JSON 字符串时会被解析，常见的缺右括号、尾随文本会尝试修复；
- 未知工具、参数解析失败、异常、超时都转成失败结果，不影响同批其他调用；
- `max_concurrency` 控制并发上限（默认 4）；
- `ToolResult.to_message()` 可直接拼进下一次模型请求的消息列表。

## bash 的执行细节

- `command` 必填；`timeout` 默认 300 秒、最大 3600 秒；`workdir` 相对工具工作目录；
  `max_output_chars` 默认 20000，0 表示不限制；
- 子进程放在独立进程组，超时 `killpg` 整组，连同后台子进程一起清理；
- 读取管道时按字节上限持续消费，超限部分丢弃但不停止读取，
  避免 `yes` 这类命令撑爆内存或阻塞子进程；
- 输出超限时保留头尾、中间省略，并标记“已截断”；
- 退出码非 0 时 `success=False`，`render_for_llm` 仍展示完整输出和退出码；
- 危险命令表只在命令开头（或 `;`、`&&`、`||` 之后）匹配，`echo shutdown` 不会误伤；
- 设置 `allow_commands` 后，管道/分号拆出的每一段首命令都必须在允许列表内；
- `get_call_timeout()` 返回「命令超时 + 10 秒清理宽限」。

## fetch_webpage 的行为

- 只接受 `http/https`；`file://` 等协议直接拒绝；
- 默认超时 30 秒、最大 120 秒；单次响应最多读取 2 MB；
- HTML 用标准库 `html.parser` 转正文：跳过 `script/style/noscript` 等，
  块级标签换行，压缩空白；纯文本/JSON 原样返回；
- 按响应头 `charset` 解码，缺失时按 UTF-8；
- 图片、音视频、PDF、压缩包等二进制类型直接返回失败；
- 正文超过 `max_chars`（默认 20000）时保留头尾、标记“已截断”；
- 支持 `allowed_domains` 域名允许列表（含子域名）；
- 同步 `urllib` 请求放在 `asyncio.to_thread` 里执行，不阻塞事件循环；
- 不做 JS 渲染，也不处理登录/Cookie，需要这些能力时再换 httpx / 浏览器。

## edit_file 的替换规则

- 默认要求 `old_string` 在文件中**唯一匹配**；
- 多处匹配时补充上下文或设置 `replace_all=true`；
- `old_string == new_string` 会被拒绝；
- `old_string` 为空时只用于创建新文件或写入空文件；
- 只处理 UTF-8 文本，二进制和超大文件会被拒绝。

## 新增一个工具

- 文件工具：在 `file/` 下新建 `<工具名>_tool.py`，继承 `FileTool`，实现 `_run`；
- 命令行工具：在 `shell/` 下新建 `<工具名>_tool.py`，复用 `ShellUtils`；
- web 工具：在 `web/` 下新建 `<工具名>_tool.py`，复用 `WebUtils`；
- 最后在对应包的 `__init__.py` 导出，并加入工厂函数。

卡片策略：只读工具用默认的 `parallel_safe=True、idempotent=True`；
写操作和命令执行要显式传 `parallel_safe=False、idempotent=False`。

## 统一约定

- 路径相对 `base_dir` 解析，默认 `allow_outside=False`；
- 预期内的错误返回 `ToolOutput(success=False, error=...)`，不抛异常；
- 遍历时跳过 `.git`、`.venv`、`__pycache__`、`node_modules` 等目录；
- 单文件、单次命令输出、单次 HTTP 响应都有大小上限。

## 下一步

- Agent 主循环 + LLM 客户端：把模型返回的 tool_calls 交给 `ToolExecutor`；
- `web_search`：先确定搜索提供商（Serper / Bing / 自建），复用 `WebUtils`；
- 权限模式：在允许列表之外，补 ask/deny 模式与人工确认；
- 工具扩展：REST、MCP、`tool_search`。
