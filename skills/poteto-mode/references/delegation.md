# 子代理调度

主代理和继续派单的子代理都按本页选人并启动任务。
在执行前确认目标工作区、授权范围、任务角色和交付证据。

## 选平台

先读 `git config --global --no-includes --get ownerStack.platform`。
已设 `rex` 或 `paseo` 时只探测首选平台，未设置时依次探测 Rex 和 Paseo，取第一个可达的平台。
宿主窗口外也要探测实际连接。

- Rex 可通过已连接的 rex-pack MCP，或可执行的 `rex-pack` 和能连上服务的 `rex --autostart=false session ls --json` 使用。
  macOS 的外部终端可临时将 `~/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS` 加入 PATH 后再探测。
- Paseo 可通过已连接的 Paseo MCP，或在目标 daemon 上用 `paseo daemon status --json` 核实 `connectedDaemon` 为 `reachable`。
  后续操作保持同一个 Host、daemon 和工作区。
- 所选平台未装、未启或被环境阻断时，使用宿主提供的子代理并说明回落原因和能力限制。
  宿主也不支持派单时自行依次完成可执行的步骤，明确列出未完成的并行竞赛和独立评审。

## 选人

每次派单前读取当前名单。
Rex 用 `rex-pack workers --configured` 或对应 MCP 工具，按 `name` 和 `notes` 选人，传 worker ID。
Paseo 用 `list_profiles`，按 `notes` 选取 Profile，展开为 `create_agent` 或 `paseo run` 参数。
采用人选自身的模型和推理设置，按任务难度、专业能力和所需工具匹配。
宿主回落时沿用宿主可用配置。

不得派给明确禁止承担该职责的人选，尤其要区分调研、写代码、判断和验收。
平台已连通但读不到选人依据（例如只有 Paseo CLI）或无人符合要求时，暂停受影响的派单，向负责人说明缺口，请其补齐配置或明确指定合格人选。
不能通过换通道绕过限制。

候选和对抗评审优先选不同厂商，只有一个厂商时照实标明。
需要异厂商评委时核实厂商，无法满足则报告缺席，不计作通过。

## 执行和回收

- 盲测由主代理按本页选人并隔离每组可见的文件、路径和简报。
  对盲测参与者跳过下方常规启动要求，只提供该组允许的材料，不附加技能、调度页或启动文件，不让候选继续派单。
  若委派给其他执行者组织盲测，派单时明确说明该例外优先于常规启动要求。
- 常规派单首行写 `Read <绝对路径>/worker.md before anything else.`，使用执行者可访问的本技能目录。
  每份常规简报都要附上本页的可访问路径，要求执行者在继续派单前先读本页并向下一层传递。
  直接执行 playbook 的委派任务还须要求先读同目录的 `SKILL.md` 全文及 Principles。
  随后写明目标、基线、范围、交付物与验证方式。
- 并行写入或嵌套派单时隔离工作树或输出目录，明确起点和可写范围。
  Rex 用 `rex-pack launch --worktree`，Paseo 可创建 `isolation: worktree` 的工作区。
  审查未提交修改时，新工作树默认不含脏改动。
  只读检查可直接指向当前工作区并核对前后状态，需要写复现文件时先准备独立副本，带上暂存、未暂存和范围内的未跟踪文件。
- 通过 MCP 派单时，Rex 的 `launch` 显式传入目标工作区的绝对路径 `dir`，以 `wait` 和 `result` 核对结果。
  Paseo 通过 `create_agent` 绑定目标工作区，站外通过 `get_agent_status` 和 `get_agent_activity` 核对结果。
- 使用 CLI 时，Rex 窗格内用 `rex-pack launch -w <id>`，窗格外指定 `--session <id> --tab`、`--session <id> --block <block:UUID>` 或 `--new-session`，也可经 HTTP MCP。
  保存任务 ID，并发启动后用 `rex-pack wait <job...>` 和 `rex-pack result <job>` 核对结果。
- Paseo 站内派单后等通知，站外使用 CLI 时用 `paseo run --workspace <id> ... --no-wait --json`。
  记录完整 agent ID，通过 `paseo ls --json`、`paseo logs` 和 `paseo permit ls --json` 核对后台任务和最终答复。
  空闲状态不能证明任务完成。
- 遇到提问先核对请求 ID 和授权，按平台机制答复，权限审批和保密输入交给人。
  核验并整合成果后才按显式 ID 用 `rex-pack cleanup <job>` 或归档获准的 Paseo 工作区。
  保留未经确认的文件和未整合成果。
