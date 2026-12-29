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
  任务未知、待授权、待答复或输入不符时，先核实原单，不因超时重发。
- 每个新的写入者需要独立工作树。
  `--review` 允许多位评审查看相同候选，程序比较提交、暂存、未暂存和未忽略的新文件。
  `candidate_changed` 为真时重新评审。
  这项检查不能限制文件写入，也不能发现两次检查之间已经撤销的改动。
  程序只协调本机登记的委托，另行核对外部写入者和子模块。
- 按简报名保存原文、任务、轮次、目录、分支与提交。
  重收核对原件，已有不同内容的同名收据不会被覆盖。
  绑定、在途尝试和收据摘要由本机 `~/.local/state/owner-stack/dispatch/` 保存。
  工作记录移动、原服务改变或绑定缺失时先核实原任务，仓库内容不能证明回收权。
- [Rex](../../skills/setup-owner-stack/references/rex-pack.md) 在首次派单时自建位置，跨进程按记录复用。
  收件后仅尝试可续做的收窗。
  结项会阻止新派单，核对全部轮次与实际占用，按单结束对话，最后只删除核实为空的自建位置。
  用户明确指定的已有位置按借用处理。
  遇到未知占用保留现场，核实后可再次结项。
  API 31 的判空与删除分两次调用，结项期间避免其他客户端向专用位置添加内容。
- [Paseo](../../skills/setup-owner-stack/references/paseo.md) 支持站外已授权的本机 daemon 和已登记的工作区。
  续发入队后核对实际消息，收件查原始输入、最终回复及结束状态。
  站内缺少宿主调用身份、远端或工作区未登记时停止自动派单。
  结项保留 Agent 和工作区。

结项可能触发执行端自身的对话归档，不删除工作树或分支。
需要交接、继续返工或仍有未决任务时保留记录和位置。
