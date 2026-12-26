# 与上游的关系

本仓库 fork 自 [backnotprop/pstack](https://github.com/backnotprop/pstack)，它是 `cursor/plugins/pstack` 的独立镜像。

## 边界

pstack 里有两层东西：一个 agent 怎么把一件事做好的手艺，和谁来做、按什么步骤走、用哪个模型的编排。
本仓库让 `owner-mode` 与 `poteto-mode` 并列共存、互不建立关系：两者共享手艺技能，统一通过 `rex-pack` 或 `paseo` 选人与调用子代理（平台不可达时，`poteto-mode` 回落到当前宿主内置子代理）。

- 自有内容只在 `skills/owner-mode/`、`skills/setup-owner-stack/`、`skills/poteto-mode/references/delegation.md`、`docs/harness/rex-paseo.md`、`plugins/paseo-worktree-project/`、`plugins/rex-session-panel/`、`.github/` 和 `GLOSSARY.md`。
- 上游内容默认原样保留，调度差异由 Git 补丁记录，整项删除的内容列入下表。
- 仓库里有什么，安装的人就装到什么：不想要的上游技能在这里删，不靠安装工具逐个关。

`python3 .github/scripts/stack.py check` 守住这三条，每个 PR 都跑。
rex-pack 用的是 [账本版](https://github.com/lideming0815/rex-pack-ledger)，在它自己的仓库里开发，不参与 pstack 同步，本仓库也不含它的代码。
用哪个版本只记在安装脚本的 `PIN` 和 `TREE`（提交及其源码树）。
更新时先推送到账本版并核实远端提交，再改这两个值。


## 不取的上游内容

判断标准：会被本仓的 `rex-pack` / `paseo` 选人机制替代、只属于 Cursor 私有平台，或与本仓首页冲突的上游内容，整个不取。
这些内容仍在 `pstack` 分支上，下面的对照表和每周的报告照常能读到它们。

| 上游路径 | 为什么不取 |
| --- | --- |
| `skills/setup-pstack/` | 模型与角色选择统一走 Paseo Profile 或 rex-pack 已配人选，不再维护第三套 `pstack-models.md`；不取它也让上游技能保持全部仅显式触发 |
| `automations/` | Cursor Automations 驱动的云端自动化流程，本仓覆盖的宿主不运行 |
| `README.md` | 上游的首页；本仓库的首页是 `.github/README.md` |

新增一行时，同一个提交里把那个路径删掉。

## 克制改动的上游文件

下表记录四个主要调度入口，供同步报告说明改动意图。
完整的逐行差异以 [调度补丁](upstream-patches/delegation.patch) 为准，包括独立技能、步骤表、子代理说明及宿主指南。
Agent 只需读取交付文件和[调度规则](../skills/poteto-mode/references/delegation.md)。

| 上游路径 | 改动范围 | 原因 |
| --- | --- | --- |
| `skills/poteto-mode/SKILL.md` | Subagents 与 Harness | 统一选人、派单和回落 |
| `skills/arena/SKILL.md` | Phase A 到 C | 候选人和跨厂商评委须符合角色限制 |
| `skills/interrogate/SKILL.md` | Fan out | 选择评审者并保留未提交改动 |
| `skills/swarm/SKILL.md` | Phase A/B | 并行任务按平台派单并隔离写入 |

改动调度时，先审查相对上游共同祖先的文档差异，再执行 `python3 .github/scripts/stack.py patch`。
默认只更新补丁已覆盖的文件，新增路径须显式给出，如 `python3 .github/scripts/stack.py patch skills/example/SKILL.md`。
补丁不能修改技能元数据。
复核补丁与交付文件并一起提交。
`stack.py check` 在临时索引中重放补丁，逐文件比对内容和模式，检查调度引用和已淘汰的指令。
未被补丁覆盖的上游文件仍须保持原样。

## 分支

- `main`：留下的上游内容加自有内容，安装从这里取。
- `pstack`：始终等于上游的 `main`，只快进，不在上面提交。
- `upstream-sync`：由 `upstream` 工作流维护，是 `main` 合入上游最新提交后的结果，用来开 PR。

## 上游更新怎么进来

1. `upstream` 工作流每周一把上游的 `main` 推到 `pstack` 分支；有新内容时在 `upstream-sync` 分支上运行 `stack.py merge`，开一个合入 `main` 的 PR。
   也可以在 Actions 页面手动触发。
2. `stack.py merge` 合入上游提交时，“不取的上游内容”里的路径一律保持删除，包括上游在这些目录里新增的文件。
   合入前在新上游版本上试放补丁，合入后按同一版本复核交付文件，通过后再提交。
   试放冲突会在改变工作树前停止。
   在独立同步分支手动合入新版上游，保留整项删除，逐处核对冲突并保留双方仍需的行为。
   完成合并提交后重新生成和审查补丁，运行检查，通过后再推送。
3. PR 正文是 `stack.py report` 的输出和合入后的检查结果：取用过的来源哪些变了、技能与步骤表的增减、触发方式的变化、可执行文件的变化。
4. 逐条回看。
   上游新增的技能默认保留，按“不取的上游内容”判断是否整项删除，并检查新增派单路径。
   落点要跟着改的，也推到这个分支上。
5. 用“Create a merge commit”合入。
   压缩合并或变基会丢掉与上游的共同祖先，下一次更新会把全部上游内容重新当成改动。
   仓库设置里已只保留合并提交这一种方式。

手动做同样的事：

```bash
git fetch origin && git fetch https://github.com/backnotprop/pstack.git main
git push origin FETCH_HEAD:refs/heads/pstack
git switch -c upstream-sync origin/main
python3 .github/scripts/stack.py report "$(git merge-base origin/main origin/pstack)" origin/pstack
python3 .github/scripts/stack.py merge origin/pstack
git push -u origin upstream-sync && gh pr create --base main --head upstream-sync
```

上游镜像停止同步时，按根目录 `MIRROR.md` 的步骤把 Cursor 的原文同步到 `pstack` 分支，其余流程不变。

## 取用对照表

自有内容里用自己的话写进去的做法，各取自上游哪个文件。
上游改了这些文件时，回看对应的落点。
两张表与“克制改动的上游文件”表都由 `stack.py` 读取：标题与第一列的反引号路径保持现在的写法。
“边界”里“自有内容只在”一行也由它读取：自有路径只在那一行增删，目录以 `/` 结尾。

| 上游文件 | 我们的落点 | 取了什么 |
| --- | --- | --- |
| `skills/principle-subtract-before-you-add/SKILL.md` | `owner-mode/SKILL.md` 成形“按可独立验收的结果切票” | 删除排在改造之前 |
| `skills/poteto-mode/playbooks/refactoring.md` | `core.md`“行为不变的改动”；`owner-mode/assets/brief.md` 交付证据表、`SKILL.md` 核对交付、`assets/charter.md` 目的与验收 | 动结构前先录行为基线、改完用同一份记录比对 |
| `skills/principle-explain-the-number/SKILL.md` | `core.md`“报告量出来的数字” | 数字带次数、波动和量法 |
| `skills/poteto-mode/playbooks/bug-fix.md` | `owner-mode/assets/brief.md` 交付证据表“修 bug”行 | 从原始入口复现失败 |
| `skills/poteto-mode/playbooks/hillclimb.md` | `owner-mode/assets/brief.md` 交付证据表“用时或指标”行 | 固定量法、基线值与目标值 |
| `skills/figure-it-out/SKILL.md` | `owner-mode/SKILL.md` 成形；`assets/charter.md` 目的与验收、改动地图与先后 | 先有基线，按前后对照验收；风险最大的未知项排最前 |
| `skills/interrogate/SKILL.md` | `owner-mode/assets/brief.md` 评审单 | 复现附命令与输出，区分已证实的问题与待验证风险 |
| `skills/poteto-mode/SKILL.md` | `owner-mode/references/principles.md` | 按遇到的问题查原则 |
| `skills/poteto-mode/playbooks/feature.md` | `owner-mode/references/principles.md` 成形的切票行与新能力行 | 拆分骨架与并行工作，梳理状态与分支 |

从上游新取用一条做法时，在表里加一行。
