# 在 Paseo 派单

直接读本页，不运行安装或同步命令。

## 选人和定位

每次新派在目标 Host 读 `list_profiles` 的全部 `notes`，核对指定人选、职责、工具、运行权限与任务边界。
没有合格人选、只有 CLI 读不到依据或配置与任务冲突时，暂停该单，请负责人补齐或明确指定合格配置，不猜模型、不换通道绕过。
运行权限不授予任务权限；把本次读写范围写进简报。

- MCP `create_agent` 用 `provider/model`，把已配置的 `modeId`、`thinkingOptionId`、`systemPrompt` 放进 `settings`，`options` 放进 `settings.features`，未设项省略。
  不传 Profile 名代替配置。
- CLI `paseo run` 对应 `--provider`、`--model`、`--mode`、`--thinking`。
  0.21.6 无法直接传齐系统提示和 features；缺任何必要设置就用能完整表达的授权入口，否则暂停。

1. 固定 `serverId`，在执行示例和等待脚本的环境中只导出目标 `PASEO_HOST` 或 `PASEO_HOME`，不能只给探测命令加 `--host`。
   在执行端核实主检出和真实候选目录，按主仓找唯一 `projectId`，按项目和目录复用 `workspaceId`，同名不算证据。
   用 `inspect_workspace` 及项目清单核实归属；0.21.6 的 `workspace ls` 只有项目显示名，不能单独证明项目 ID。
   CLI 示例用 `project ls` 复核显示名唯一且对应已确认的 ID，重名时改查能直接返回归属的入口。
   找已有目录时也查 `workspace ls --background`，仅后台可见的 Workspace 不能假定 `run --workspace` 能找到，先停下核对，不重复创建。
2. 已有外部树尚未登记且获准登记时，用 `create_workspace(isolation: local, path, projectId)` 或 `paseo workspace create --isolation local --path "$ticket_dir" --project "$project" --json`。
   不能假设 MCP 会触发 CLI 的归组插件；创建后复查实际项目和路径，缺失、错归或多解都先停，不再建一个。
3. 独立评审在冻结的原 Workspace 另开 Agent，核对 HEAD、暂存、未暂存和范围内未跟踪文件，不启动第二个写入者。
   写入隔离按授权准备带齐候选的副本；确需从提交新建托管树才用 `isolation: worktree`、`mode: branch-off` 和已核实的 `baseBranch`，不指望自动带入未提交内容。

## 派到已核实的 Workspace

MCP 传目标 `serverId`、`workspaceId`、`title`、`labels: { ticket: <票号> }` 和任务。
标题写票号、用途和轮次，不改简报首行。
以下 CLI 示例用 `jq`，仅用于已独立确认 `project` 和完整人选配置的场景。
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

保留完整 `serverId / projectId / workspaceId / agentId`，复核实际人选、配置和目录，不以 Profile 名推断运行现状。
启动超时或回执缺失、不符时，先在原 Host 按 Workspace、标签、时间和输入找回，查全分页及后台任务；未确认旧写入者已停止，不重派、不切平台。

## 在途和交回

- 站内等通知；站外查 `get_agent_status`、`get_agent_activity` 或 `paseo ls --all --global --json`、`paseo logs "$id" --json`、`paseo permit ls --json`。
  按请求 ID 区分提问和审批，在授权内答复并确认生效，权限和保密输入交给人。
  等待返回、空闲或一条通知都不证明后台结束，另查 `waitingOn`、`backgroundWork` 和执行者内部派单。
- 运行中追加显式指定 `activeTurnBehavior` 或 `paseo send --behavior`，Agent 默认 `steer`，普通调用者默认 `interrupt`。
  `steer` 尝试当前纠偏，可能排队；`queue` 等下一轮；`interrupt` 打断重开，须有授权。
  看 `guidance`、投递状态和实际活动，拒绝、排队或未知都不算立即生效，要求停写时另核实已停止。
- 用本轮输入事件或可唯一定位的日志边界核对最终答复，关联实际候选和改动，先保存原文再开新轮。
  中断、缺报告或无法区分轮次时，保留上一轮，不把它当成本轮结果。
- 归档 Workspace 影响其中所有 Agent 和终端，最后一个引用消失时可能删除托管树，外部树可能保留。
  只处理已整合、无人使用、明确获准的资源，核实返回和残留；不归档共享主控，不顺带删除项目或分支。
