# Rex 批次

派单和接手前，先读相对本页的 `../../setup-owner-stack/references/rex-pack.md`，按它选人、定位、派发、查回执和收尾。
缺页先补齐同级技能，不运行配置命令，不临时另开 Session。

- 把核实过的 Session 和父 Pane 完整 ID 留在看板，续批先确认仍属本项目和派单者。
  `batch.py start` 只绑定平台，不选窗格。
- 用 `batch.py start` 或 `show` 返回的本批目录作 `batch_dir`，把每份简报存到该目录内，以票号、用途和轮次作 `title`。
  先执行下面的检查，成功后才用共享页的 CLI `-f "$brief"` 派单，不能用 MCP 正文代替。

```sh
brief=$(python3 - "$batch_dir" "$brief" <<'PY'
from pathlib import Path
import sys
batch, brief = (Path(p).resolve(strict=True) for p in sys.argv[1:])
if (batch / 'platform').read_text().strip() != 'rex' or not brief.is_relative_to(batch):
    sys.exit('需要本批次内的 Rex 简报文件')
print(brief)
PY
) || exit 1
```

- 派出后立即运行 `batch.py show <批次>`，在首份收据前就应查到本批 Job。
  若漏列，按原 ID 对账并在交接中明确标出，不把漏列当作已停止。
  `rex-pack view --session "$session" --once` 看工作区、报告与 CI，启用快捷键后也可按 `⇧⌘J`。
- 默认在本票工作区派单，由所有者按授权提交，执行者不改 Git 状态。
  仅用户点名特殊编排时，用 `rex-pack playbooks` 核对实际生效的正文、范围和错误，按明确授权覆盖模型、推理或速度。
- `send` 返工前先按[收据说明](receipts.md)运行 `record`，它会取原文、核对轮次、列出改动并尝试安全收窗，不必再取一次或清理。
  需要独立判断时在实际候选上另开 Job；收窗不代表归档，删除工作树另走批次归档检查。
