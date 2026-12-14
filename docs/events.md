# 本机回调和会话规则

用 HTTP POST 发送 JSON 到 `http://127.0.0.1:8766/api/state`。旧地址 `/event` 也可使用。只做演示时用 8769 端口。请求需要 `Content-Type: application/json`，正文最多 16384 字节。客户端应只发送状态，不附带提示词、路径、聊天正文或账号信息。

在模拟面板启动后，可以在 PowerShell 试跑以下示例。

```powershell
$endpoint = 'http://127.0.0.1:8769/api/state'
$event = @{agent='codex'; session_id='work-a'; turn_id='turn-a'; state='thinking'; seq=1}
Invoke-RestMethod -Uri $endpoint -Method Post -ContentType application/json -Body ($event | ConvertTo-Json)
$event.state = 'await'
$event.seq = 2
Invoke-RestMethod -Uri $endpoint -Method Post -ContentType application/json -Body ($event | ConvertTo-Json)
$event.state = 'idle'
$event.seq = 3
Invoke-RestMethod -Uri $endpoint -Method Post -ContentType application/json -Body ($event | ConvertTo-Json)
```

每次重跑需换一组会话和回合编号。服务会忽略已经结束的回合。

| 字段 | 要求 | 用法 |
| --- | --- | --- |
| agent | 必填 | codex、claude_code、cursor、antigravity、qoderwork、trae_code、dsh。先在面板中开启 |
| state | 必填 | thinking 表示工作，await 等待确认，idle 结束。确认后若任务继续，发 thinking |
| session_id | 推荐 | 1 至 160 字符的匿名字符串，同一个对话保持不变。兼容 thread_id 和 sessionId |
| turn_id | 推荐 | 每个新回合换一个编号，回合内保持一致，最长 160 字符。不要复用已关闭的编号 |
| seq | 推荐 | 每个助手的每个会话单调递增的非负整数，小于 2 的 63 次方。切换回合仍要递增 |
| outcome | 建议结束时发送 | 默认 completed。失败或中止发 failed、error、aborted 或 cancelled，不显示成功灯 |

HTTP 200 表示服务接受了格式正确的请求，过期或重复事件可能被忽略。HTTP 400 表示助手未开启、未知助手或参数错误。HTTP 403 表示来源或主机不符合本地面板要求。可用 GET `/api/health` 查看版本和模拟标志，GET `/api/view` 查看匿名 sessions、助手级 queue、收到灯光指令的 lit_agent 和发送结果 synced。接口只适合受信任的本机进程使用。

## 如何处理不完整的事件

- 当前最多保留 256 个活跃会话。顺序号和已结束回合分别保留最近 2048 个记录，退出时清空。没有编号或序号的事件只按收到顺序处理。多个对话请务必传 session_id。
- 日志优先采用结构化会话标识，否则按文件区分。每种助手最多跟踪最近 128 个候选文件，每次读取每个文件末尾最多 1 MiB。仅解析已经换行的完整记录，丢弃异常格式和过长记录。会话的原始 ID 和文件路径不对面板开放。
- 工作中默认连续 15 分钟没有可识别状态才超时。等待确认至少保留 2 小时。超时、检测到日志来源进程退出、手动移出和显式失败均不显示成功灯。长任务可重复发送同状态心跳。进程运行状态仅用于辅助判断。
- 日志和回调同时描述同一个会话时要使用相同的会话标识。无法保证它们一致时，优先选择一个来源。如果某个工具把多个对话写到同一文件又不包含会话标识，请用带编号的回调。
- 如需自定义日志位置，源码版可在项目根目录创建 `agent_light_config.json`，安装版将这个文件放在 `%LOCALAPPDATA%\T88AgentLight`。例如 `{"agents":{"cursor":{"log_globs":["~/example-logs/**/*.jsonl"],"idle_timeout":1800}}}`。重启生效。Qoder 的项目 JSONL 路径会额外加入。已有的灯光开关以面板保存的设置为准。
