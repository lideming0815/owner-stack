# owner-stack

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/overview-dark.svg">
    <img src="assets/overview-light.svg" width="100%" alt="owner-stack 让 owner-mode 与 poteto-mode 并列共存、互不建立关系；两者共享 pstack 的手艺技能，统一通过 Paseo 或 rex-pack 选人与调用子代理（平台不可达时 poteto-mode 回落宿主内置子代理）；另加一份共用约定，一起装进 Claude Code、Codex、Pi、Gemini CLI、Antigravity 等 agent。">
  </picture>
</p>

本仓库 fork 自 [pstack](https://github.com/backnotprop/pstack)，让两套编排模式并列共存、互不建立关系：自有批次指挥 `owner-mode`，与收回的上游 Playbook 编排 `poteto-mode`（含 `arena`、`swarm`、`interrogate`、`figure-it-out` 等）。
两者共享同一目录里的 pstack **手艺**技能，并统一通过 [Paseo](https://paseo.sh) 或 [rex-pack 账本版](https://github.com/lideming0815/rex-pack-ledger) 选人与调用子代理（平台不可达时，`poteto-mode` 自动回落到当前宿主内置子代理）。
适用于 Claude Code、Codex、Pi、Gemini CLI、Antigravity 等支持 [Agent Skills](https://agentskills.io) 的工具。

## 里面有什么

| 技能 | 作用 | 触发 |
| --- | --- | --- |
| [`owner-mode`](../skills/owner-mode/SKILL.md) | 仓库所有者：确认一批任务的目标与授权，组织实现和独立评审，按实际结果验收与交接 | 说“作为仓库所有者推进” |
| [`poteto-mode`](../skills/poteto-mode/SKILL.md) | 上游 Playbook 编排：22 份单任务流程、`arena`、`swarm`、`interrogate`、`figure-it-out` 与原样 `worker.md`，优先按 [Rex/Paseo 映射](../skills/poteto-mode/references/delegation.md) 选人与调度 | 输入 `/poteto-mode`、`/arena`、`/interrogate` 等 |
| [`setup-owner-stack`](../skills/setup-owner-stack/SKILL.md) | 设置协作平台（`rex` / `paseo`）或把[共用工程约定](../skills/setup-owner-stack/core.md)装进各家 agent 的全局规则文件 | 输入 `/setup-owner-stack` |
| pstack 的手艺技能 | `how`、`why`、`blast-radius`、`no-prose`、`tdd`、`teach`、24 条 `principle-*` 等，沿用上游方法，各自的 `SKILL.md` 开头写了用途 | 输入 `/<技能名>`；`owner-mode` 按需查[原则索引](../skills/owner-mode/references/principles.md)，`poteto-mode` 同目录相对路径直读 |

`setup-pstack`、`automations` 与上游根目录 `README.md` 继续不取，模型与角色选择统一走 Paseo Profile 或 rex-pack 已配人选（取舍和调度补丁见 [UPSTREAM.md](UPSTREAM.md)）。
负责人、所有者、派单、轮次、收据这些协作用词的含义见[术语表](../GLOSSARY.md)。

自有技能用中文写成。
`owner-mode` 与 `poteto-mode` 各自决定怎样协作，共用[四个派单动作](../docs/harness/rex-paseo.md)。
两种安装都保留同级 `setup-owner-stack` 目录，派单不运行设置命令。
Rex 在首次派单时创建专用位置，结项只回收自己创建的位置。
Paseo 从本机 MCP 读取人选并核对已有工作区。
每次新派都按最新的 `notes` 选人，服务能连但标准入口或必要配置缺失时暂停该单。
`owner-mode` 的独立评审另开上下文，按风险和授权选择模型；`poteto-mode` 平台不可达时回落宿主内置子代理。

## 安装

技能都在 `skills/` 下，用 [skills 命令行](https://skills.sh)安装：

```bash
npx skills add lideming0815/owner-stack --skill '*'   # 全选技能，再选 agent
npx skills update                         # 以后更新
```

使用 poteto-mode 或单独调用协作技能时，一起安装整套技能，保留同级目录和技能内的 references。
只复制单个技能会缺少依赖。
使用完整指南、宿主说明和仓库脚本时，按下方“本地开发”用克隆加软链。

### 首装与切换

仅使用所有者模式时，选择 `owner-mode` 和 `setup-owner-stack`，两端官方技能可以共存，由用户在客户端管理。
原先用安装工具装了 `paseo-owner` 的，先核实新技能可用，再用原工具移除旧技能；开发软链更新后重跑 `stack.py link`。
旧 `.paseo-owner/` 批次留在原处，续批仍核对原 Paseo 任务。

```text
/setup-owner-stack status
/setup-owner-stack init rex
/setup-owner-stack use rex
/setup-owner-stack use paseo
/owner-mode 这批用 Rex，作为仓库所有者推进 #123
/setup-owner-stack reset
```

`init` 先预览，确认后才安装；`use` 和 `reset` 只设置或清除所有工程共用的默认平台，不同步规则、不启停插件、不迁移在途任务。
旧的仓库级 `ownerStack.platform` 不再生效，也不会被删除。
续批看原绑定，新批按本批明示、全局默认、唯一可信宿主的顺序选择，不明确时先问。
详见[安装与撤销](../skills/setup-owner-stack/references/install.md)。
在 Rex 里启用[会话面板快捷键](../plugins/rex-session-panel/README.md)后，按 `⇧⌘J` 就能查看各工作区的子会话、报告和 CI。
Paseo 另有可选的[工作树归组插件](../plugins/paseo-worktree-project/README.md)。

### 装共用约定

共用约定是执行者一侧的默认做法，共十条：授权范围内自己定、越界才停下，交付时给出可核对的证据。
派单仍须独立写明本票的授权边界和验收要求。
它是可选的，装之前先读一遍[正文](../skills/setup-owner-stack/core.md)。

装好 `setup-owner-stack` 技能后，在任意一家 agent 里输入：

```
/setup-owner-stack
```

它先备份，再把约定写进各家全局规则文件开头的一个标记段里，文件里原有的内容不动。
以后 `setup-owner-stack` 技能有更新时，更新后再输入一次。

个人的习惯想让各家 agent 都遵守的，写在 `~/.agents/rules/personal.md`，它会接在共用约定之后一起写入。

## 本地开发

改技能的人用克隆加软链：仓库里的全部技能链进本机装了的每一家 agent，克隆里是什么，各家读到的就是什么。

```bash
git clone https://github.com/lideming0815/owner-stack
cd owner-stack
python3 .github/scripts/stack.py link          # 全部技能软链进各家的技能目录
python3 skills/setup-owner-stack/sync.py       # 把共用约定同步到各家规则文件
python3 .github/scripts/stack.py update        # 以后更新：拉取、补链新技能、清掉失效的软链、同步约定
```

- 这台机器上不再用安装工具装本仓库的技能：`link` 发现某个技能已由安装工具管理时会拒绝，并提示先在那里卸载。
- 克隆当前检出的分支就是各家 agent 读到的版本，所以克隆留在 `main`，改动在单独的工作树里做：`git worktree add ../owner-stack-dev -b <分支>`。
- `python3 .github/scripts/stack.py status` 看软链现状，`unlink` 撤销，`link claude codex` 只链指定的几家。
- 提交前运行 `python3 .github/scripts/stack.py check` 和 `python3 .github/scripts/test_sync.py`。
- 补丁重放与安装回归运行 `python3 .github/scripts/test_delegation.py`。
- 自动派单与回收运行 `python3 .github/scripts/test_managed.py` 和 `python3 .github/scripts/test_paseo_dispatch.py`。
- 跨仓身份、回合证据及失败恢复运行 `python3 .github/scripts/test_dispatch_recovery.py`。
- 窗格唤醒、目录收件、分段原文和失败停写运行 `python3 .github/scripts/test_dispatch_evidence.py`。
- 同树另派、Paseo 空闲回收与多段错误核验运行 `python3 .github/scripts/test_dispatch_lifecycle.py`。
- 执行者换人后的独立工作树、迟到写入和工作区核对运行 `python3 .github/scripts/test_dispatch_isolation.py`。
- 评审候选的文件内容与执行权限运行 `python3 .github/scripts/test_dispatch_candidate.py`。
- 收据冲突与中断恢复运行 `python3 .github/scripts/test_dispatch_receipt.py`。
- 准备中断、投递结果未知和续发归属运行 `python3 .github/scripts/test_dispatch_delivery.py`。
- 两种模式的 CLI 示例运行 `python3 .github/scripts/test_dispatch.py`，首份收据前的续批、MCP 请求和并发收取运行 `python3 .github/scripts/test_handoff.py`。
  两者都需要 `jq`，使用隔离数据，不发真实任务。
- 平台与插件回归运行 `python3 .github/scripts/test_owner.py` 和 `node --test .github/scripts/test_worktree.mjs`（Node 24 以上）。

## 与上游的关系

本仓库 fork 自 [backnotprop/pstack](https://github.com/backnotprop/pstack)，后者是 `cursor/plugins/pstack` 的独立镜像，作者 Lauren Tan（poteto），MIT 许可。
上游内容默认原样留着，调度差异集中记录在 [Git 补丁](upstream-patches/delegation.patch) 中。
每周同步时在临时索引里重放补丁，核对交付内容后开 PR。
边界、排除规则和补丁维护方法、分支和升级步骤见 [UPSTREAM.md](UPSTREAM.md)。

自有内容同样以 MIT 许可发布。
