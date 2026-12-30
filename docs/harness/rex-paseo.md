# 用工作记录派单

[Owner](../../skills/owner-mode/SKILL.md) 管授权、批次和验收。
[Poteto](../../skills/poteto-mode/references/delegation.md) 管 playbook、盲测、嵌套和宿主回落。
两者只共用[派单程序](../../skills/setup-owner-stack/scripts/dispatch.py)。
普通派单不需要选择窗口、查询原生编号、手写收据或运行配置技能。

## Owner 从 Desktop 开批，跨仓收件

以下示例用 `batch` 表示 `python3 <owner-mode 目录>/scripts/batch.py`。
从 Desktop 主仓运行，`$H` 和 `$D` 分别指向已准备的 Hub 和 Desktop 工作树根目录。
开批时用可重复的 `--repo` 追加获准的仓库。
`$B` 是开批命令输出的目录。
在其中写好各轮简报，每轮一个新的 UTF-8 Markdown 文件。

```sh
batch start upgrade --repo ../nexbot-hub
batch people "$B"
batch assign "$B/T1-impl-1.md" --at "$H" --to "$dev"
batch assign "$B/T2-impl-1.md" --at "$D" --to "$dev"
batch show "$B"
batch collect "$B/T1-impl-1.md" --wait
batch collect "$B/T2-impl-1.md" --wait
```

`$dev` 和 `$critic` 从人选列表按备注、能力和授权选择。
核实两份收据后，在 Hub 实际送审版本上另开独立评审，把 Desktop 的返工交回原实现者。

```sh
batch assign "$B/T1-review-1.md" --at "$H" --to "$critic" --review "$sha"
batch assign "$B/T2-fix-1.md" --continue T2-impl-1
batch collect "$B/T1-review-1.md" --wait
batch collect "$B/T2-fix-1.md" --wait
```

重新打开终端用 `batch show upgrade`。
无需切到 Hub 或复制结果，四份原文分别在 `$B` 的同名 JSON 内。
核实交付终点且获准结束全部对话后才运行 `batch collect "$B" --finish`。
旧批次沿用原绑定，手工旧单继续按[原始收据](../../skills/owner-mode/references/receipts.md)核对。

## 交接给另一位执行者

`--at` 指定获准使用的起点。
首次派单使用这棵工作树，`--continue` 让原执行者在原目录返工。
只要本机记录显示该工作树曾派给执行者，新简报另派时程序就从当前候选创建独立 Git 工作树，即使旧记录已经结项。
另一份评审也遵守这条规则。
历史上已经把同一棵树交给多个任务时，暂停原地续做，改用新简报另派。

例如，A 交回报告后，B 接手实现。

```sh
batch assign "$B/T1-next.md" --at "$H" --to "$next"
batch collect "$B/T1-next.md" --wait
jq '{source_cwd, source_head, cwd, head}' "$B/T1-next.json"
```

即使 A 稍后又在 `$H` 运行，B 的相对路径写入、暂存和提交也在自己的目录完成。
收据里的 `source_cwd` 和 `source_head` 记录复制起点，`cwd` 和 `head` 指向实际交付。
继续以 B 的成果派单时，取 B 的 `cwd` 作为下一次 `--at`。
简报按当前目录约束写入，避免指示执行者切回旧路径或旧分支。

独立树位于 `~/.local/share/owner-stack/worktrees/`，以分离 HEAD 检出，保留暂存、未暂存和未忽略的新文件。
忽略文件、依赖目录和子模块内部改动不会自动复制。
复制前后核对 Git 身份和内容，遇到冲突、越界软链、无法完整复制或平台工作区不符时停止派单。
准备失败后核对命令输出的目录和平台登记，派发结果未知时先查原任务。
程序不会自动合并、推送、删除工作树或归档 Paseo 工作区。
交付时核对提交和未提交内容，合入后按仓库约定清理。

隔离范围是本机登记的工作树和 Git 索引。
工作树仍共享 Git 仓库和引用，不能阻止程序显式写入其他绝对路径、切换分支或访问共享外部服务。

## Poteto 从宿主窗口外复核文档

用 `dispatch` 表示 `python3 <setup-owner-stack 目录>/scripts/dispatch.py`。
`$R` 是本次独立的工作记录目录，放在候选之外。
`$G` 是文档工作树，`$sha` 是该树的送审提交。
按本次 playbook 约定的可见范围准备 `audit.md`。

```sh
dispatch people "$R"
dispatch assign "$R/audit.md" --at "$G" --to "$critic" --review "$sha"
dispatch show "$R"
dispatch collect "$R/audit.md" --wait
```

核对复核意见、材料范围和厂商独立性。
确认无需续做且获准结束对话后，运行 `dispatch collect "$R" --finish`。
另一轮独立工作使用另一个目录。

## 状态与收尾

- `show` 可指定目录或单份简报，只读查证。
  `collect` 可指定简报或收取目录中一份已交回的报告。
  `--wait` 默认等待 60 秒，也可指定秒数，单次平台调用另有超时。
  对仍在运行的 Rex 窗格，`collect --wait` 会在剩余时限内调用原生等待并复查本轮状态。
  Rex 主机因额度不足自动等待且没有未决请求时，收取目录会继续查找其他已交回的报告。
  点名单份简报仍显示等待原因。
  窗格有未决请求时暂停收件，在原窗格答复后用同一条命令继续等待。
  任务未知、待授权、待答复或输入不符时，先核实原单，不因超时重发。
- 每个新的写入者需要独立工作树。
  收据记录上一轮交回的内容，不能证明执行者此刻已停写。
  在未结项记录里，向同一工作树另派前，程序会跨记录复查仍保留的执行者，每个任务只查最新轮次。
  原任务恢复运行、有未决请求或无法核实停写时，先用 `show` 核对原任务。
  复查通过后仍按上面的规则分配独立工作树。
  派单时绑定仓库和工作树身份，续做和收件时复查授权。
  工作树改名后仍被占用，须恢复原工作树或核实停写。
  即使在旧路径重新检出同一仓库，也不能用它收取原单。
  `--review` 允许多位评审查看相同候选，程序比较提交、暂存、未暂存和未忽略的新文件。
  使用独立树评审时，原候选或副本变化均须复核。
  `candidate_changed` 为真时重新评审。
  这项检查不能限制文件写入，也不能发现两次检查之间已经撤销的改动。
  程序只协调本机登记的委托，另行核对外部写入者和子模块。
- 按简报名保存原文、任务、轮次、目录、分支与提交。
  重收核对原件，已有不同内容的同名收据不会被覆盖。
  绑定、在途尝试和收据摘要由本机 `~/.local/state/owner-stack/dispatch/` 保存。
  工作记录移动、原服务改变或绑定缺失时先核实原任务，仓库内容不能证明回收权。
  升级前缺少工作树身份的在途记录须单独核实，不按当前路径补认。
- [Rex](../../skills/setup-owner-stack/references/rex-pack.md) 在首次派单时自建位置，跨进程按记录复用。
  取原文前后和尝试收窗后都要核实停写，原窗格仍在工作时保留占用。
  只尝试收起可续做的窗格。
  若窗格保留到结项，再向同一工作树派单前会复查它是否恢复活动。
  对已取消、失败或无报告的任务，核实已停写、没有执行窗格和未决输入后，`collect` 会在本机记录失败凭据，返回非零并允许另派。
  失败轮次不能用 `--continue`，结项时仍要复查。
  结项会阻止新派单，核对全部轮次与实际占用，按单结束对话，最后只删除核实为空的自建位置。
  用户明确指定的已有位置按借用处理。
  遇到未知占用保留现场，核实后可再次结项。
  自建位置已经消失时，只有同一服务实例能确认全部任务结束且没有剩余执行窗格，才直接登记结项。
  API 31 的判空与删除分两次调用，结项期间避免其他客户端向专用位置添加内容。
- [Paseo](../../skills/setup-owner-stack/references/paseo.md) 支持站外已授权的本机 daemon 和已登记的工作区。
  交接时在原项目登记新工作树，核对新工作区 ID、所属项目和实际目录后才创建 Agent。
  首发前校验标题长度，保留简报原文件摘要和实际投递文本。
  续发入队后核对消息 ID，已读状态不参与成功判定。
  0.21.6 的日志省略结束事件且可能截短正文，程序在原服务的本机 `paseo.db` 中只读核对输入、成功标记和最终回复的全部分段。
  续发、同树另派和结项时重新核对执行者活动、未投递消息和原回合证据。
  空闲进程被回收后，可照常用原简报收件或用原目录结项。
  `closed` 只说明运行时已关闭，仍须核实成功回合及原文，或核实失败与停写凭据。
  缺少证据时显示待核实，不能收件、续发或结项。
  若本轮失败，`collect` 核实原任务、系统错误、待发输入和后台活动后，保存停写凭据并返回非零。
  仅当程序提示系统错误缺少回合号，且已另外查明确属本单、全部执行者均已停写时，才点名原简报运行 `dispatch collect "$R/audit.md" --confirm-stopped`。
  Owner 批次用 `batch collect "$B/audit.md" --confirm-stopped`。
  该确认不能跳过队列、请求和后台活动检查。
  失败单允许用新简报另派，不能续发，同树另派和结项都会复查停写凭据。
  站内缺少宿主调用身份、远端或工作区未登记时停止自动派单。
  结项保留 Agent 和工作区。

结项可能触发执行端自身的对话归档，不删除工作树或分支。
需要交接、继续返工或仍有未决任务时保留记录和位置。
