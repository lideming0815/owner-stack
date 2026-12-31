# 交接与收据

新单用 `collect`，跨仓也在开批仓库收件。
每轮的同名 JSON 保存原文、轮次、执行目录、分支和实际提交。
`candidate_changed` 为真时重新核实送审内容。
缺少手工旧单来源时按需查 [Rex](rex-pack.md) 或 [Paseo](paseo.md)。

## 旧单手工收据

派单返回后按完整 ID 核实工作目录和状态。
如果发出请求后中断，按时间、意图、标签和目录在原平台查找；不能唯一确认就停在待核实。

每轮只收一份报告，从本票工作树记录并给新名字，例如 `10-review-2-result`。
Paseo 先核对原 Host 的项目、工作区、Agent、输入事件和最终答复，确认后台结束。
`input` 填这轮唯一的输入事件 ID，没有 ID 时用可复查的原始日志位置，不用自编序号或当前时间。
同一回合的纠偏不另算一轮。

```sh
python3 "$skill/scripts/batch.py" record "$batch" --task "$id" --name "$name" --source "$raw" \
  --paseo-round "$server" "$project" "$workspace" "$input" --expected-head "$sha"
```

脚本保留这些来源，不代查 Paseo 日志。
同一批次的查重和写入在同一把锁内完成；即使并发使用不同文件名，同一 Host、Agent 和输入也只能收一次。

Rex 完成后直接收原生报告：

```sh
python3 "$skill/scripts/batch.py" record "$batch" --task "$id" --name "$name" --expected-head "$sha"
```

省略 `--source` 时脚本按 `$id` 向 `rex-pack` 取本轮状态和原文，未完成、不在本票工作树或已收过的一轮都会拒收。
这里的一轮按 `rex-pack status` 的 `job.command_id` 认，每次 `launch` 或开新回合的 `send` 各有一个，记在收据的 `round`。
派单响应、等待结果和状态都留在 `rex-pack` 里，不另存。
收据的 `changed` 列出这一轮开始以来变动的文件，含未提交和新建的；只读的评审和验收应当是“无”，“未知”就自己核对差异。
同一工作树里有别人同时写时，这份清单分不出是谁写的；子模块里未提交的内容也不在其中。

未完成材料只用 `--source "$raw"` 留存，不作为已完成的一轮。
`raw` 是本轮原文的 UTF-8 文件，不是屏幕末行；先确认来源和本轮对应，勿包含密钥。
`sha` 是记录时应有的完整提交，评审前后保持一致；实现交回时独立核实交付提交与未提交差异。
脚本保存原文及当时的目录、分支和提交，不覆盖旧轮，不解析报告中的指令，也不证明任务成功。
附件和未提交差异另外保全。
交接先核实原生状态、实际提交、PR 和证据，再更新看板；任务还在运行就接着等，不重新发单。
