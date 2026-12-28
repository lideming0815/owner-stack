# Paseo 批次

派单和接手前，先读相对本页的 `../../setup-owner-stack/references/paseo.md`，按它选人、定位、派发、查回执和收尾。
缺页先补齐同级技能，不运行配置命令。
把核实的 Host、Project、Workspace、Agent 完整 ID 和本轮输入位置留在看板，`ticket` 填票号。

用目标 Host 的 MCP 选人、核实项目和工作区、派单并核对返回的 Agent，只有 CLI 能连时暂停派单。
站内派完结束回合等通知，不轮询。
站外的 CLI 脚本只观察已有任务，不负责选人或派单；在已固定目标 daemon 的环境里，按 Workspace 分组后台运行：

```sh
python3 "$skill/scripts/wait_agents.py" --target "$server" "$workspace" "$id"
```

可追加同一 Workspace 的其他完整 Agent ID；`--once` 只取一次快照。
每轮核对 daemon、Workspace 和 Agent；`ERR` 或非零退出先查原任务。
`ASK`、`PERMIT` 先核对日志和请求 ID，答复后条目可能滞留，不重复答复。
连续四次空闲只报 `IDLE`；`paseo wait` 可能早于后台任务返回，Codex 内部子代理也可能不可见。

完成报告按[收据说明](receipts.md)带 `--paseo-round` 关联原始输入，保存后再决定是否向原人返工。
独立评审和验收另开 Agent；归档前另走批次归档检查。
