# Paseo 接入与旧单核对

`scripts/dispatch_paseo.py` 从站外连接已授权的本机 MCP，使用已登记的工作区。
程序核对返回的消息和日志，收件不归档 Agent，结项不删除工作区。
起点曾派过单时，调度器先创建独立 Git 工作树，再用 `create_workspace` 的 `isolation=local` 和原项目 ID 登记新目录。
创建回执、列表和详情必须指向同一个新工作区，不能复用旧工作区 ID。
若登记失败，核对已创建的独立目录和工作区，不向原目录派单。
0.21.6 的 `logs` 省略结束事件，收件时用只读连接从当前主机的 `paseo.db` 查询该 Agent 的有效时间线。
同一回合的 `turnMetrics` 只证明成功结束。
按作用域和回复起始行从 `timeline_text` 读取原始分段，逐段核对序号和范围，完整解码后才计算摘要。
原 Agent 在收件后仍能自主开轮。
未结项前，同树另派、续发与结项都要复查最新轮次、后台活动、权限和未投递消息。
空闲回收后的 `closed` 快照可能省略 `activeTurn`，仍须确认没有待处理权限，并按原时间线重验成功报告或失败凭据。
系统错误按完整的 `lastError` 核对，保留正文中的空行，错误码和诊断可另起段落。
系统错误还须匹配原输入和当前错误，确认没有活动回合、未决请求、后台工作和未投递消息。
缺少回合号时须先独立确认错误归属和停写事实，再对原简报用 `collect --confirm-stopped` 留证。
单独的 `error`、历史保存异常和缺失的原文都不能解除占用。
首发按服务的 `trim()` 核对，排队续发须匹配队列消息 ID 和实际投递的正文。
直接启动时保留服务确认，返回了消息 ID 就按该 ID 核实。
续发超时且没有投递凭据时保留待核实状态，即使相邻输入的正文一致，也不能据此收件、登记停写、结项或自动重发。
站内需要原宿主的调用身份和父子通知，不能改用本机外部身份代发。
以下原生步骤用于核对旧单、宿主内通道和异常情况，不用于重发结果未知的请求。

主代理和嵌套派单都以 MCP 为标准入口。
服务可达但入口、选人依据或必要配置缺失时，暂停该单并说明缺项，不猜模型、不降配、不自动换入口。

## MCP 选人、定位和派发

1. 固定目标 `serverId`，每次新派都在该主机的 MCP 连接上调用 `list_profiles({})`，读全部 `notes`。
   0.21.6 的名单取自当前 daemon，不能靠传 `serverId` 查询另一台主机的人选。
   核对职责、工具、额度与授权，找不到合格人选就停；运行权限不授予任务权限，读写范围写进简报。
2. 在执行端核实主检出和候选绝对目录，按主仓确认唯一 `projectId`，用 `list_workspaces` 指定 `serverId`、`cwd` 和 `includeBackground: true` 查已有工作区。
   `hasMore` 为真时缩小范围或补查完整清单，不能据截断结果认定未登记。
   仅当外部树尚未登记且获准登记时，调用 `create_workspace`，显式给 `serverId`、`isolation: local`、`path` 和主仓的 `projectId`，不依赖插件推断。
   新建和复用都要用 `inspect_workspace({serverId, workspaceId})` 核对主机、项目 ID、工作区 ID 和目录，缺失、错归或多解就停，不再建一个。
3. 独立评审在冻结的原 Workspace 另开 Agent，核对 HEAD、暂存、未暂存和范围内未跟踪文件，不启动第二个写入者。
   写入隔离按授权准备带齐候选的副本；确需从提交新建托管树才用 `isolation: worktree`、`mode: branch-off` 和已核实的 `baseBranch`，不指望自动带入未提交内容。
4. 用 `create_agent` 传完整人选设置和 `initialPrompt`，标题写票号、用途和轮次，不改简报首行。
   下列 `jq -e` 过滤器只生成或核对 MCP 请求，不发送任务。
   `target` 是事前核实的 `{serverId, projectId, workspaceId, cwd}`，`inspection` 是检查返回的 `structuredContent`，`profileHost` 是名单来源主机 ID，`profile` 是选中的完整原项。
   另给 `title`、`ticket`、`brief` 字符串；只有生成唯一请求才调用一次，不把 Profile 名当参数。

```jq
def text: type == "string" and test("\\S");
.target as $t | .profile as $p | .inspection as $w
| select(.profileHost == $t.serverId and
    all(["serverId", "projectId", "workspaceId", "cwd"][]; . as $k | ($t[$k] | text) and $t[$k] == $w[$k]))
| select(all(.title, .ticket, .brief, $p.provider, $p.model; text))
| {name: "create_agent", arguments: {
    serverId: $t.serverId, workspaceId: $t.workspaceId,
    title, labels: {ticket}, initialPrompt: .brief,
    provider: ($p.provider + "/" + $p.model),
    settings: ($p | {modeId, thinkingOptionId, systemPrompt, features: .options} | map_values(select(. != null)))
  }}
```

核对原 `target`、已发送的 `request` 和 `create_agent` 的 `reply`（成功时取 `structuredContent`，报错、超时或未收到时填 `null`）。
返回完整 Agent ID 才转入跟踪；返回 `list_agents` 请求就只查原任务，不重发 `create_agent`。

```jq
.request.arguments as $a | .reply as $r
| if ($r.agentId | type == "string" and test("\\S")) and
     $r.serverId == $a.serverId and $r.workspaceId == $a.workspaceId and $r.cwd == .target.cwd and
     $r.type == ($a.provider | split("/")[0]) and
     ($a.settings.modeId == null or $r.currentModeId == $a.settings.modeId)
  then $r.agentId
  else {name: "list_agents", arguments: {
    serverId: $a.serverId, workspaceId: $a.workspaceId, labels: $a.labels, includeBackground: true
  }} end
```

保留完整 `serverId / projectId / workspaceId / agentId`，按标签、时间、目录和原始输入核对实际执行者及回合。
创建回执不含全部模型设置，查状态和活动复核，不能确认的标明未验证。
找回时包括后台记录，结果被截断就继续核对，不能唯一定位或未确认旧写入者停止时不重派、不切平台。

## CLI 受限兼容示例

CLI 通常只辅助站外等待、查日志、查权限和取原文。
示例和等待脚本只导出目标 `PASEO_HOST` 或 `PASEO_HOME`，不能只给探测命令加 `--host`。
仅在负责人明确指定 CLI 派单且已独立核实主项目和完整配置时才使用下例，不作为 MCP 缺失时的回落。
0.21.6 的 `paseo run` 无法传齐系统提示和 features，需要这些设置就停。
`workspace ls` 只有项目显示名，须和 `project ls` 交叉核实；重名或仅 `--background` 可见时先停，不重复登记。
`server` 和 `workspace` 填完整 ID，`ticket_dir` 填执行端规范绝对路径，`brief` 是本机简报文件；按配置设置 `mode` 和 `thinking`，没有则取消设置。

```sh
(
  set -eu
  : "${project:?}" "${server:?}" "${workspace:?}"
  case ${ticket_dir:?} in /*) ;; *) exit 1 ;; esac
  test -f "$brief"
  test -s "$brief"
  prompt=$(cat "$brief")
  daemon=$(paseo daemon status --json)
  printf '%s\n' "$daemon" | jq -e --arg s "$server" '.connectedDaemon == "reachable" and .serverId == $s' >/dev/null
  spaces=$(paseo workspace ls --json)
  name=$(printf '%s\n' "$spaces" | jq -er --arg w "$workspace" --arg d "$ticket_dir" '
    [.[] | select(.workspaceId == $w)] | select(length == 1 and .[0].cwd == $d) | .[0].project | select(length > 0)') ||
    { echo '无法确认 Workspace 和候选目录' >&2; exit 1; }
  projects_json=$(paseo project ls --json)
  printf '%s\n' "$projects_json" | jq -e --arg n "$name" --arg p "$project" '
    [.[] | select(.name == $n) | .projectId] == [$p]' >/dev/null
  set -- --provider "${provider:?}" --model "${model:?}"
  if [ -n "${mode:-}" ]; then set -- "$@" --mode "$mode"; fi
  if [ -n "${thinking:-}" ]; then set -- "$@" --thinking "$thinking"; fi
  reply=$(paseo run --workspace "$workspace" --title "${title:?}" --label "ticket=${ticket:?}" \
    "$@" --no-wait --json -- "${prompt:?}")
  printf '%s\n' "$reply"
  id=$(printf '%s\n' "$reply" | jq -er --arg d "$ticket_dir" 'select(.cwd == $d) | .agentId | select(length > 0)')
  paseo ls --all --global --json | jq -e --arg a "$id" --arg w "$workspace" '
    [.[] | select(.id == $a) | .workspaceId] == [$w]' >/dev/null
)
```

启动后沿用上面的回执核对和找回规则，非零退出也不能证明未派出。

## 在途和交回

- 站内等通知；站外查 `get_agent_status`、`get_agent_activity` 或 `paseo ls --all --global --json`、`paseo logs "$id" --json`、`paseo permit ls --json`。
  按请求 ID 区分提问和审批，在授权内答复并确认生效，权限和保密输入交给人。
  等待返回、空闲或一条通知都不证明后台结束，另查 `waitingOn`、`backgroundWork` 和执行者内部派单。
- 运行中追加显式指定 `activeTurnBehavior` 或 `paseo send --behavior`，Agent 默认 `steer`，普通调用者默认 `interrupt`。
  `steer` 尝试当前纠偏，可能排队；`queue` 等下一轮；`interrupt` 打断重开，须有授权。
  看 `guidance`、投递状态和实际活动，拒绝、排队或未知都不算立即生效，要求停写时另核实已停止。
- 完成报告必须关联本轮原始输入事件 ID 或可唯一定位的原始日志位置，核对最终答复、实际候选和改动，先保存原文再开新轮。
  中断、缺报告或无法区分轮次时，保留上一轮，不把它当成本轮结果。
- 归档 Workspace 影响其中所有 Agent 和终端，最后一个引用消失时可能删除托管树，外部树可能保留。
  只处理已整合、无人使用、明确获准的资源，核实返回和残留；不归档共享主控，不顺带删除项目或分支。
