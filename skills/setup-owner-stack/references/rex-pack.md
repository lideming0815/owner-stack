# Rex 接入与旧单核对

日常派单由 `scripts/dispatch_rex.py` 调用下列接口。
程序按工作记录创建和复用独立位置，调用者无需处在 Rex 窗口内。
用户明确指定已有位置时，`assign` 同时传 `--session` 和 `--block` 的完整 ID，只借用，无法核实时停下。
`collect` 先核对收据冲突并暂存完整报告，再尝试可恢复的收窗。
复查执行者仍已停写、工作树身份未变后，才正式写入收据。
`collect --finish` 按本机创建回执、服务实例和实际占用核对后，才结束自有任务并回收自建位置。
以下手工步骤用于旧单、借用位置或异常核对，不能用来重发结果未知的请求。

标准入口是 rex-pack CLI，主代理和嵌套派单都用 `launch -f` 传简报文件。
MCP 连接只能说明服务可达，正文派单不会把简报路径记入账本。
缺 CLI、目标位置或选人依据时暂停该单并说明缺项，不自动改用 MCP 或运行安装命令。

## 选人和定位

每次新派都重新运行 `rex-pack workers --configured`，按指定人选、`name` 和 `notes` 核对职责，用 `id` 派单。
核对 provider、模型、推理、速度和审批设置，按实际通道判断能否提问、纠偏和重开。
名单不证明已登录，Pi 的登录阻塞要看窗格。
缺依据、无人胜任或能力冲突就暂停该单，不换通道规避，不自行覆盖配置、增加 `--trust` 或 `--trust-hooks`。
把授权和限制写进任务，备注不会代传，运行权限也不是任务授权。

1. 优先复用本项目已确认的 Session 和派单者的父 Pane，交接时带上完整 ID。
   直属终端可对照 `rex --autostart=false whoami --json` 和 `rex --autostart=false block inspect "$parent" --json`，确认 `session_id`、`block.block_id` 和窗口仍相符。
   共享后台、远端或代理转发时先从调用方或已核实的交接取得目标，再查归属；环境变量、焦点、同名 Session 或仅剩一个 Pane 都不能证明意图。
   目标不明只问缺的身份，不试开空间。
2. 核对执行端真实绝对目录、HEAD、暂存、未暂存和范围内未跟踪文件。
   同一候选只留一个写入者；独立评审冻结候选，另起 Job 看原目录，不另建树。
   需要写入隔离时先准备获准的副本；只有允许从当前提交建树、建分支并要求执行者提交时才用 `--worktree`，它不带脏改动。
3. 保持默认布局，让 `layout.checkoutTabs` 按用户配置归组。
   `--tab` 和 `--new-session` 都绕过常规归组，仅在明确需要独立展示或临时空间时使用，先约定归属和回收人。
   关掉最后一个窗格也不会删除 Session。

## 派到已核实的目录

先按本次编排要求保存简报，使用执行端可读的文件路径，不把简报正文当作文件路径传递。
标题写票号、用途和轮次，不改简报首行。
CLI 示例用 `jq`，`session` 和 `parent` 填完整 ID，`brief` 指向可读的任务文件。

```sh
(
  set -eu
  command -v jq >/dev/null
  case ${session:?} in session:?*) ;; *) exit 1 ;; esac
  case ${parent:?} in block:?*) ;; *) exit 1 ;; esac
  case ${ticket_dir:?} in /*) ticket_dir=$(cd -P "$ticket_dir" && pwd -P) ;; *) exit 1 ;; esac
  test -f "$brief"
  test -s "$brief"
  job=$(rex-pack launch --session "$session" --block "$parent" -d "$ticket_dir" \
    -w "${worker:?}" --label "${title:?}" -f "$brief")
  printf '%s\n' "$job"
  printf '%s\n' "$job" | jq -e --arg s "$session" --arg p "$parent" --arg d "$ticket_dir" '
    .worker_session == $s and .worker_parent == $p and .workdir == $d and
    (.id | length > 0) and (.command_id | length > 0)' >/dev/null
)
```

保留 Job ID 和 `command_id`，对照回执的实际人选、配置、目录、`worker_session`、`worker_parent` 与任务状态。
用 `rex-pack log --job "$id" --json` 核对 `job.launch.detail.brief` 指向本次简报，缺失时按原 ID 对账，不补发。
启动中断、回执不符或缺 ID 时，先按标题、时间、简报和目录查 `rex-pack ls --all`、`rex-pack log --all --json` 和原 Job；显式定位不靠 `recover` 代领。
未确认原写入者停止，不重派、不切平台。

## 在途和交回

- `rex-pack wait "$id" --timeout 10m` 后用 `rex-pack status "$id"` 核实，超时、`blocked`、`error` 或缺报告都找原 Job。
  结构化提问核对请求和序号后，在授权内用 `rex-pack answer "$id" "$request" --seq "$seq" "$text"`；Pi 在窗格里答，权限和保密输入交给人。
- 运行中 `send` 可能只纠偏当前轮，Pi 窗格会拒绝，不能把发送当成已生效。
  要立即停写时按授权停止并核实，不能等下一轮冒充停止。
- 已完成时用 `rex-pack result "$id" --keep` 取原文，前后核对 `job.command_id` 相同、`done` 且无待发指令。
  先把本轮原文、候选与改动关联，再按需 `send` 开新轮；新轮中断不沿用旧结论。
  需要 `resume` 时先查原状态和可重开性。
- 只收窗且保留续发时，用 `rex-pack cleanup "$id" --done --if-reopenable "$command_id"`，读回实际结果。
  不带 `--keep` 取结果可能关窗；普通 `cleanup` 会终止续发，还可能处理工作树，`wt cleanup` 可能删分支。
  确认成果已整合、无人使用且每项副作用都获准才处理指定资源，否则保留并说明。
