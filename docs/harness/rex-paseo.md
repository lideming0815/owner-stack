# pstack 通过 Rex（rex-pack）与 Paseo 调度

本文件定义 `poteto-mode` 及路由技能（`arena`、`swarm`、`interrogate`、`figure-it-out`）在本仓库中如何统一选人与调用子代理。
`poteto-mode` 及其 `worker.md` 保持原有工作流与自治约定，本文件只替换模型选择与子代理执行通道。

## 1. 平台判定与兜底

先读取全局平台偏好：

```sh
git config --global --no-includes --get ownerStack.platform
```

按以下顺序路由，以**平台是否实际可达**为准，而不以“是否在 Rex / Paseo 窗口内”为准：

1. **Rex（`rex-pack`）优先**（偏好为 `rex`，或未设偏好但 Rex 可达）：
   - 先核实 `rex-pack` 可执行且 `rex --autostart=false session ls --json` 能连上 Rex Server，或当前会话已挂载 `mcp__rex-pack__*` 工具。
   - 在 Rex 外部宿主（如 Antigravity 或普通终端）若默认 `PATH` 找不到 `rex`，可检查 macOS 路径 `~/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex`（建议软链到 `~/.local/bin/rex`）。
   - **在 Rex 窗格内**（存在有效 `REX_BLOCK`）：直接 `rex-pack launch -w <id> ...` 派生到父窗格右侧或 checkout tab。
   - **在 Rex 窗格外**（无 `REX_BLOCK` 但 Rex Server 可达）：使用显式定位参数 `--session <id_or_label> --tab`、`--session <id> --block <block:UUID>` 或 `--new-session`（或使用 `rex-pack` HTTP MCP），并保存返回的 `job ID` 供后续 `wait`、`status`、`result`、`send`、`cleanup` 使用。
2. **Paseo**（偏好为 `paseo`，且 `paseo daemon status --json` 显示 `connectedDaemon` 为 `reachable`）：
   - 在 Paseo 站内运行时，派单后等待系统通知。
   - 在 Paseo 站外运行时，通过 `paseo run ... --no-wait --json` 派单，并借助 `paseo ls --json`、`paseo logs`、`paseo permit ls --json` 跟进状态与回报。
3. **兜底：宿主内置子代理**：
   - 仅当首选平台未安装、未启动、不可达或受沙箱/无 shell 限制时启用。
   - 此时按 `skills/poteto-mode/SKILL.md` 的 **Harness** 节及同目录 `claude-code.md`、`antigravity.md`、`hermes.md` 回落到当前宿主的内置子代理工具（`Agent`、`spawn_agent`、`invoke_subagent`、`task` 等）。
   - 汇报时明确说明本次回落到了宿主内置子代理，并如实注明 `arena`、`interrogate` 等多模型环节的单厂商限制。

## 2. 选人与模型（替代 setup-pstack 与 pstack-models.md）

本仓库不维护 `setup-pstack` 与 `pstack-models.md`，也不使用上游硬编码的 Cursor 模型 slug（如 `claude-opus-5-5-xhigh-fast`、`claude-fable-5-2-high`、`gemini-4-neon-xhigh`）。

- **Rex**：运行 `rex-pack workers --configured` 读取已配置人选，按 `name` 和 `notes` 选人，向 `-w` 传 `id` 而非展示名。
  除非用户显式要求覆盖，否则不额外传 `-m` 或 `-e`，沿用人选自身配置。
- **Paseo**：调用 `list_profiles` 读取已配置 Profile，按 `notes` 选人并展开为 `create_agent` 或 `paseo run` 参数。
- **严格遵守 `notes` 边界**：`notes` 里明确禁止某人选承担的工作（例如不写代码、不下判断、不做评审或验收），在 `feature`、`swarm`、`arena`、`interrogate` 与 cross-judge 中都不得分派给该人选。
- **跨厂商席位**：`arena` 候选、`arena` cross-judge 与 `interrogate` 评审优先从符合 `notes` 要求的不同厂商/模型人选中选取。
  若已配置且符合条件的人选不足两个厂商，按可用人选执行并如实说明单厂商限制，不为凑数违背 `notes`。

## 3. Cursor Task 概念映射

| 上游概念 | Rex（`rex-pack`） / Paseo 对应做法 |
| --- | --- |
| `Task` + `run_in_background: true` | 并发执行多条 `rex-pack launch`（或 Paseo 异步建任务），再统一 `rex-pack wait <job...>` 并 `rex-pack result <job>` 取回完整报告。 |
| `poteto-agent` 与启动指令 | 保留 `poteto-mode` 原有启动约定：派单首行写 `Read <poteto-mode目录绝对路径>/worker.md before anything else.`；需要 `poteto-agent` 规则时紧接着要求先读完整 `SKILL.md` 及 Principles，随后给出目标、范围与产物要求。 |
| `environment: "cloud"` 与并行写入（`arena`、`swarm` 写切片） | 使用 `rex-pack launch --worktree`（或 Paseo `isolation: worktree`）隔离工作树，非代码产物也可指定独立输出目录（如 `/tmp/arena-<slug>/candidate-<n>/`）。 |
| `readonly: true` 只读检查 | 不加 `--worktree`，在任务说明中要求只读、不改动文件，结束后核对 `git status`。 |
| `interrogate` 评审未提交改动 | `rex-pack --worktree` 从当前 `HEAD` 建树且不含未提交改动；评审当前脏工作树时，直接指向当前工作区（限定只读并核对 `git status`），或先准备独立副本并施加当前 diff 后再派单。 |
| 子代理嵌套拉起平台子代理 | 不禁止；子代理再派生写任务时应使用 `--worktree` 或划分互不重叠的文件边界，并记录显式 job ID 避免工作区写冲突。 |
| `blocked` / `ASK` / `PERMIT` | 按平台真实机制响应（`rex-pack answer`、窗格审批或 `paseo permit`），权限审批与保密输入交给人确认。 |
| 清理与回收 | 核验并整合改动后，按显式 job ID 运行 `rex-pack cleanup <job>`（或 Paseo 归档）；未整合的改动仅在用户确认后才使用 `--force`。 |
