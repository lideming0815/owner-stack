# Rex 批次

派单和接手前，先读相对本页的 `../../setup-owner-stack/references/rex-pack.md`，按它选人、定位、派发、查回执和收尾。
缺页先补齐同级技能，不运行配置命令，不临时另开 Session。

- 把核实过的 Session 和父 Pane 完整 ID 留在看板，续批先确认仍属本项目和派单者。
  `batch.py start` 只绑定平台，不选窗格。
- 用批次目录内的派单文件作 `brief`，以票号、用途和轮次作 `title`。
  `batch.py show` 和面板按派单路径找 Job；`rex-pack view --session "$session" --once` 看工作区、报告与 CI，启用快捷键后也可按 `⇧⌘J`。
- 默认在本票工作区派单，由所有者按授权提交，执行者不改 Git 状态。
  仅用户点名特殊编排时，用 `rex-pack playbooks` 核对实际生效的正文、范围和错误，按明确授权覆盖模型、推理或速度。
- `send` 返工前先按[收据说明](receipts.md)运行 `record`，它会取原文、核对轮次、列出改动并尝试安全收窗，不必再取一次或清理。
  需要独立判断时在实际候选上另开 Job；收窗不代表归档，删除工作树另走批次归档检查。
