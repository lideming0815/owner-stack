#!/usr/bin/env python3
"""owner-stack 仓库的维护工具。

用法：
  stack.py check                检查自有内容与上游内容的边界，不通过时退出码 1
  stack.py patch [文件…]         重建调度补丁，新增路径须显式给出
  stack.py report <旧> <新>     用 Markdown 报告上游两个提交之间需要回看的变化
  stack.py merge <提交>         把上游的提交合进当前分支，不取的内容保持删除；清单外有冲突时退出码 1
  stack.py link [agent…]        把仓库里的全部技能软链进 agent 的技能目录（默认本机装了的每一家）
  stack.py update               拉取当前分支，补链新技能、清掉失效的软链，并同步共用约定
  stack.py unlink               删除指向本克隆的软链
  stack.py status               列出各家技能目录里本仓库技能的状态

agent 可选：claude、codex、pi、gemini、antigravity。
"""
from __future__ import annotations

import filecmp
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACK = "origin/pstack"
PATCH = ROOT / ".github/upstream-patches/delegation.patch"
GUIDE = "skills/poteto-mode/references/delegation.md"
SOURCES = ROOT / ".github/UPSTREAM.md"
# 自有路径只写在 UPSTREAM.md 的“自有内容只在”一行：以 / 结尾的是目录，其余是单个路径。
OWN = re.findall(r"`([^`]+)`", next(
    (line for line in SOURCES.read_text(encoding="utf-8").split("\n") if line.startswith("- 自有内容只在")), ""))
OWN_PATHS = [path for path in OWN if path.endswith("/")]
OWN_FILES = set(OWN) - set(OWN_PATHS)
OWN_SKILLS = [path.split("/")[1] for path in OWN_PATHS if path.startswith("skills/")]
SCRIPT_EXT = {".py", ".sh", ".bash", ".zsh", ".mjs", ".cjs", ".js", ".ts", ".rb", ".pl", ".ps1"}
IGNORED = {"__pycache__", ".DS_Store"}


def git(*args: str, check: bool = True, env=None) -> str:
    result = subprocess.run(["git", "-C", str(ROOT), *args], env=env, capture_output=True, text=True)
    if check and result.returncode:
        sys.exit(f"git {' '.join(args)} 失败：{result.stderr.strip()}")
    return result.stdout


def lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line]


def table(heading: str) -> list[list[str]]:
    """UPSTREAM.md 里某个二级标题下，第一列是反引号路径的表格行。"""
    rows, inside = [], False
    for line in SOURCES.read_text(encoding="utf-8").split("\n"):
        if line.startswith("## "):
            inside = line[3:].strip() == heading
        elif inside and line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rows.append([cells[0].strip("`")] + cells[1:])
    return rows


def sources() -> list[tuple[str, str, str]]:
    """对照表的行：上游文件、我们的落点、取了什么。"""
    return [(r[0], r[1], r[2]) for r in table("取用对照表") if len(r) == 3]


def removed() -> list[str]:
    """不取的上游路径；以 / 结尾的是整个目录。"""
    return [r[0] for r in table("不取的上游内容")]


def patched() -> list[tuple[str, str, str]]:
    """克制改动的上游文件：路径、改动范围、原因。"""
    return [(r[0], r[1], r[2]) for r in table("克制改动的上游文件") if len(r) == 3]


def is_removed(path: str) -> bool:
    return any(path == r or (r.endswith("/") and path.startswith(r)) for r in removed())


def exists_at(ref: str, path: str) -> bool:
    return bool(git("ls-tree", "--name-only", ref, path.rstrip("/"), check=False).strip())


def owned(path: str) -> bool:
    return path in OWN_FILES or any(path.startswith(p) for p in OWN_PATHS)


def patch_paths() -> set[str]:
    return {line.split("\t", 2)[2] for line in lines(git("apply", "--numstat", str(PATCH)))}


def rebuild_patch(extra: list[str]) -> int:
    base = git("merge-base", TRACK, "HEAD").strip()
    paths = patch_paths() | set(extra)
    for path in paths:
        if not re.fullmatch(r"(skills|agents|docs)/[a-z0-9A-Z_./-]+\.md", path) or ".." in path:
            sys.exit(f"需要相对仓库根目录的上游 Markdown 文件名：{path}")
    diff = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
               "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=M", "-U2", base,
               "--", *sorted(paths))
    if not diff:
        sys.exit("没有可登记的上游文档改动")
    PATCH.write_text(diff.replace("\n \n", "\n\n"), encoding="utf-8")
    print(f"已生成 {PATCH.relative_to(ROOT)}，请审查补丁并运行 stack.py check")
    return 0


def replay(ref: str) -> dict[str, str]:
    """隔离索引中重放补丁，返回各文件应交付的 blob ID。"""
    expected = {}
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git("read-tree", ref, env=env)
        git("apply", "--cached", "--whitespace=nowarn", str(PATCH), env=env)
        for row in lines(git("diff-index", "--cached", "--raw", "--no-renames",
                             "--no-abbrev", ref, env=env)):
            meta, path = row.split("\t", 1)
            before, after, original, blob, mark = meta[1:].split()
            if (mark != "M" or before != after or after != "100644" or owned(path)
                    or is_removed(path) or not re.fullmatch(r"(skills|agents|docs)/.+\.md", path)):
                sys.exit(f"调度补丁只允许修改已有上游 Markdown 正文：{path}")
            if path.endswith("/SKILL.md"):
                old = git("cat-file", "blob", original).partition("\n---\n")[0]
                new = git("cat-file", "blob", blob).partition("\n---\n")[0]
                if old != new:
                    sys.exit(f"调度补丁不能修改技能元数据：{path}")
            expected[path] = blob
    return expected


def delivery_problems(entries: set[str]) -> list[str]:
    problems = []
    guide = ROOT / GUIDE
    if not guide.is_file() or guide.is_symlink():
        problems.append(f"缺少调度规则：{GUIDE}")
    obsolete = re.compile(r"setup-pstack|pstack-models|claude-(?:opus|fable)-|gemini-\d+-neon|"
                          r"inherit-parent|arena runners|interrogate reviewers|swarm workers|"
                          r"run_in_background:|subagent_type:|/in-cloud\b", re.I)
    for folder in ("skills", "agents", "docs"):
        for md in sorted((ROOT / folder).rglob("*.md")):
            if "node_modules" in md.parts:
                continue
            rel = md.relative_to(ROOT).as_posix()
            content = md.read_text(encoding="utf-8")
            for i, line in enumerate(content.splitlines(), 1):
                hit = obsolete.search(line)
                if hit:
                    problems.append(f"残留旧调度规则：{rel}:{i} {hit.group()}")
            links = re.findall(r"\[(?:delegation guide|子代理调度规则)\]\(([^)]*)\)", content, re.I)
            if (rel in entries and not links) or any((md.parent / link).resolve() != guide for link in links):
                problems.append(f"调度引用错误：{rel} -> {GUIDE}")
    return problems


def explicit_only(text: str) -> bool:
    body = text.split("\n")
    if not body or body[0].strip() != "---":
        return False
    for line in body[1:]:
        if line.strip() == "---":
            return False
        if line.strip() == "disable-model-invocation: true":
            return True
    return False


def skills_at(ref: str) -> set[str]:
    files = lines(git("ls-tree", "-r", "--name-only", ref, "skills/"))
    return {f.split("/")[1] for f in files if re.fullmatch(r"skills/[^/]+/SKILL\.md", f)}


def playbooks_at(ref: str) -> set[str]:
    files = lines(git("ls-tree", "-r", "--name-only", ref, "skills/poteto-mode/playbooks/"))
    return {Path(f).name for f in files if f.endswith(".md")}


def show(ref: str, path: str) -> str:
    return git("show", f"{ref}:{path}", check=False)


def check(base: str = "") -> int:
    if subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", TRACK], capture_output=True).returncode:
        sys.exit(f"找不到 {TRACK}，先运行 git fetch origin")
    problems = []
    if not OWN:
        problems.append(f"{SOURCES.relative_to(ROOT)} 里没有读到“自有内容只在”一行")

    base = base or git("merge-base", TRACK, "HEAD").strip()
    changed = {}
    for line in lines(git("diff", "--name-status", "--no-renames", base)):
        mark, path = line.split("\t", 1)
        changed[path] = mark[0]
    for path in lines(git("ls-files", "--others", "--exclude-standard")):
        changed[path] = "A"
    patched_rows = patched()
    patched_set = {path for path, _, _ in patched_rows}
    replayed = replay(base)
    problems.extend(delivery_problems({p for p in replayed if p.endswith("/SKILL.md")}))
    for path, blob in replayed.items():
        file = ROOT / path
        if (not file.is_file() or file.is_symlink() or file.stat().st_mode & 0o111
                or git("hash-object", "--", path).strip() != blob):
            problems.append(f"交付文件与补丁重放结果不一致：{path}")
    outside = sorted(
        f for f, mark in changed.items()
        if not owned(f)
        and not (mark == "D" and is_removed(f))
        and not (mark == "M" and f in replayed)
    )
    if outside:
        problems.append(
            "改到了自有路径与已登记补丁以外的文件（请复核上游差异或排除清单）：\n  "
            + "\n  ".join(outside)
        )
    for path in removed():
        if (ROOT / path).exists():
            problems.append(f"“不取的上游内容”里的路径还在仓库里：{path}")
        if not exists_at(base, path):
            problems.append(f"“不取的上游内容”里的路径上游已经没有了，从表里去掉：{path}")
    for path in sorted(patched_set - replayed.keys()):
        problems.append(f"登记的调度入口没有对应补丁：{path}")

    upstream_skills = skills_at(base)
    for name in OWN_SKILLS:
        if name in upstream_skills:
            problems.append(f"上游出现了与自有技能同名的技能：{name}")
        skill_md = ROOT / "skills" / name / "SKILL.md"
        if not skill_md.exists():
            problems.append(f"自有技能缺少 SKILL.md：{name}")
            continue
        text = skill_md.read_text(encoding="utf-8")
        front, separator, body = text.partition("\n---\n")
        header = front.splitlines()
        fields = {line.partition(": ")[0] for line in header[1:]}
        expected = {"name", "description"}
        if name == "setup-owner-stack":
            expected.add("disable-model-invocation")
        if (not separator or not body.strip() or header[:1] != ["---"] or fields != expected or len(header) != len(expected) + 1
                or f"name: {name}" not in header or not any(re.match(r"description: \S", line) for line in header)
                or explicit_only(text) != (name == "setup-owner-stack")):
            problems.append(f"自有技能的元数据或触发方式不符：{name}")
        for doc in skill_md.parent.rglob("*.md"):
            for target in re.findall(r"\]\(([^#:)]+)(?:#[^)]*)?\)", doc.read_text(encoding="utf-8")):
                path = (doc.parent / target).resolve()
                if not path.is_relative_to(skill_md.parent.resolve()) or not path.is_file():
                    problems.append(f"技能内资源不可用：{doc.name} -> {target}")

    listed = set(re.findall(r"`([a-z-]+)`", "\n".join(
        line for line in (ROOT / "skills/owner-mode/references/principles.md").read_text(encoding="utf-8").split("\n")
        if line.startswith("| ")
    )))
    have = {name[len("principle-"):] for name in repo_skills() if name.startswith("principle-")}
    if have - listed:
        problems.append("仓库里有、owner-mode/references/principles.md 没安排时机的原则：" + "、".join(sorted(have - listed)))
    if listed - have:
        problems.append("owner-mode/references/principles.md 点了、仓库里没有的原则：" + "、".join(sorted(listed - have)))

    rows = sources()
    if not rows:
        problems.append(f"{SOURCES.relative_to(ROOT)} 里没有读到对照表")
    for path, ours, _ in rows:
        if not exists_at(base, path):
            problems.append(f"对照表里的来源文件上游已经没有了：{path}（落点：{ours}）")

    if problems:
        print("\n".join(problems))
        return 1
    print(
        f"通过：与上游 {base[:7]} 相比，{len(OWN_PATHS) + len(OWN_FILES)} 个自有路径，"
        f"{len(replayed)} 个文件与补丁重放一致，其中 {len(patched_rows)} 处克制改动的上游文件为调度入口，"
        f"{len(removed())} 处上游内容不取，对照表 {len(rows)} 行来源均在"
    )
    print("调度补丁覆盖文件：\n  " + "\n  ".join(sorted(replayed)))
    return 0


def merge(ref: str) -> int:
    """合入上游提交。不取的路径上，上游的修改与新增一律保持删除；其余冲突留给人。"""
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False):
        sys.exit("已有未完成的合并，请先处理")
    if git("status", "--porcelain"):
        sys.exit("请先保存工作树改动，再合入上游")
    ref = git("rev-parse", "--verify", ref + "^{commit}").strip()
    replay(ref)  # 先核对新版上游，补丁冲突时不改变工作树。
    result = subprocess.run(
        ["git", "-C", str(ROOT), "merge", "--no-ff", "--no-commit", ref], capture_output=True, text=True
    )
    pending = git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).strip()
    if not pending:
        print((result.stdout + result.stderr).strip() or "没有可合入的内容")
        return result.returncode
    if pending != ref or result.returncode not in (0, 1):
        sys.exit(f"无法确认合入目标 {ref}，请检查合并状态：{result.stderr.strip()}")
    for path in removed():
        git("rm", "-r", "-f", "-q", "--ignore-unmatch", "--", path.rstrip("/"))
    left = lines(git("diff", "--name-only", "--diff-filter=U"))
    if left:
        print("合并有冲突，且不在“不取的上游内容”里，需要人工处理：\n  " + "\n  ".join(left))
        return 1
    if check(ref):
        print("合入结果与上游补丁不符，请复核后提交，或运行 git merge --abort")
        return 1
    git("commit", "-q", "--no-edit", "-m", f"合入上游 {git('rev-parse', '--short', ref).strip()}")
    print(f"已合入上游 {git('rev-parse', '--short', ref).strip()}")
    return 0


def report(old: str, new: str) -> int:
    status = {}
    for line in lines(git("diff", "--name-status", "--no-renames", old, new)):
        mark, path = line.split("\t", 1)
        status[path] = {"A": "新增", "D": "删除", "M": "修改"}.get(mark[0], mark)
    out = [f"上游 `{old[:7]}` 到 `{new[:7]}`：{git('rev-list', '--count', f'{old}..{new}').strip()} 个提交，{len(status)} 个文件有变化。", ""]

    out.append("### 我们取用过的来源")
    hit = [(p, o, w) for p, o, w in sources() if p in status]
    if hit:
        out += ["", "| 上游文件 | 变化 | 我们的落点 | 取了什么 |", "| --- | --- | --- | --- |"]
        out += [f"| `{p}` | {status[p]} | {o} | {w} |" for p, o, w in hit]
        out += ["", "逐行回看：落点要不要跟着改，在本 PR 里一起改。"]
    else:
        out.append("没有变化。")

    out += ["", "### 克制改动的上游文件"]
    entries = {p: (scope, why) for p, scope, why in patched()}
    paths = patch_paths()
    hit_patched = [(p, *entries.get(p, ("调度补丁", "复核上游流程与选人规则")))
                   for p in sorted(paths & status.keys())]
    if hit_patched:
        out += ["", "| 上游文件 | 变化 | 改动范围 | 原因 |", "| --- | --- | --- | --- |"]
        out += [f"| `{p}` | {status[p]} | {scope} | {why} |" for p, scope, why in hit_patched]
        out += ["", "逐行回看：保留上游新语义并核对克制改动是否仍需保留。"]
    else:
        out.append("没有变化。")

    old_skills, new_skills = skills_at(old), skills_at(new)
    old_books, new_books = playbooks_at(old), playbooks_at(new)
    out += ["", "### 技能与步骤表的增减"]
    moved = [
        ("新增技能", sorted(new_skills - old_skills)), ("删除技能", sorted(old_skills - new_skills)),
        ("新增步骤表", sorted(new_books - old_books)), ("删除步骤表", sorted(old_books - new_books)),
    ]
    if any(names for _, names in moved):
        out += [f"- {label}：" + "、".join(f"`{n}`" for n in names) for label, names in moved if names]
    else:
        out.append("没有增减。")
    clash = sorted(set(OWN_SKILLS) & new_skills)
    if clash:
        out.append("- **与自有技能重名，需要先处理**：" + "、".join(f"`{n}`" for n in clash))

    out += ["", "### 触发方式"]
    auto = []
    for name in sorted(new_skills):
        now_explicit = explicit_only(show(new, f"skills/{name}/SKILL.md"))
        if name not in old_skills and not now_explicit:
            auto.append(f"- `{name}`：新增，可被模型自动触发")
        elif name in old_skills and not now_explicit and explicit_only(show(old, f"skills/{name}/SKILL.md")):
            auto.append(f"- `{name}`：从仅手动触发变成可被模型自动触发")
    out += auto or ["没有技能变成可被模型自动触发。"]

    out += ["", "### 可执行文件"]
    modes = {}
    for line in lines(git("ls-tree", "-r", new)):
        meta, path = line.split("\t", 1)
        modes[path] = meta.split()[0]
    scripts = sorted(
        p for p, s in status.items()
        if s != "删除" and (Path(p).suffix in SCRIPT_EXT or modes.get(p) == "100755")
    )
    if scripts:
        out += [f"- `{p}`（{status[p]}）" for p in scripts]
        out.append("")
        out.append("这些文件会在本机被执行，合入前读一遍 diff。")
    else:
        out.append("没有新增或修改。")
    print("\n".join(out))
    return 0


def agent_dirs() -> dict[str, Path]:
    home = Path.home()
    return {
        "claude": home / ".claude/skills",
        "codex": home / ".codex/skills",
        "pi": home / ".pi/agent/skills",
        "gemini": home / ".gemini/skills",
        "antigravity": home / ".gemini/config/skills",
    }


def managed_elsewhere(target: Path) -> bool:
    home = Path.home()
    return any(str(target).startswith(str(home / p) + os.sep) for p in (".cc-switch/skills", ".agents/skills"))


def different_files(a: Path, b: Path) -> list[str]:
    diff = []

    def walk(cmp: filecmp.dircmp, prefix: str) -> None:
        names = cmp.left_only + cmp.right_only + cmp.funny_files
        _, mismatch, errors = filecmp.cmpfiles(cmp.left, cmp.right, cmp.common_files, shallow=False)
        diff.extend(prefix + n for n in names + mismatch + errors)
        for name, sub in cmp.subdirs.items():
            walk(sub, prefix + name + "/")

    walk(filecmp.dircmp(a, b, ignore=list(IGNORED)), "")
    return diff


def repo_skills() -> list[str]:
    return sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))


def here(dest: Path) -> bool:
    """dest 是不是指向本克隆 skills/ 下的软链（目标不在了也算）。"""
    return dest.is_symlink() and Path(os.path.realpath(dest)).parent == (ROOT / "skills").resolve()


def link(agents: list[str]) -> int:
    dirs = agent_dirs()
    unknown = [a for a in agents if a not in dirs]
    if unknown:
        sys.exit(f"不认识的 agent：{'、'.join(unknown)}。可选：{'、'.join(dirs)}")
    backup_root = Path.home() / ".cache/owner-stack" / f"replaced-{time.strftime('%Y%m%d-%H%M%S')}"
    names = repo_skills()
    refused = 0
    selected = list(dict.fromkeys(agents or dirs))
    stale_links = {
        agent: [dest for dest in dirs[agent].iterdir() if here(dest) and not dest.exists()]
        for agent in selected if dirs[agent].is_dir()
    }
    for agent in selected:
        base = dirs[agent]
        if not base.is_dir():
            if agents:
                print(f"{agent}：未安装，跳过（{base}）")
            continue
        done = kept_as_is = 0
        for name in names:
            src, dest = ROOT / "skills" / name, base / name
            if dest.is_symlink():
                target = Path(os.path.realpath(dest))
                if target == src.resolve():
                    kept_as_is += 1
                    continue
                if managed_elsewhere(target):
                    refused += 1
                    print(f"拒绝  {dest} 由别的工具管理（指向 {target}），先在那里卸载这个技能")
                    continue
                dest.unlink()
                dest.symlink_to(src)
                done += 1
                print(f"已改指向本克隆  {dest}（原指向 {target}）")
            elif dest.exists():
                diff = different_files(dest, src)
                if diff:
                    refused += 1
                    print(f"拒绝  {dest} 是真实目录且与克隆内容不同：{'、'.join(diff[:5])}。先把差异合进克隆或移走它")
                    continue
                kept = backup_root / agent / name
                kept.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dest), str(kept))
                dest.symlink_to(src)
                done += 1
                print(f"已链接  {dest}（内容相同的原目录移到 {kept}）")
            else:
                dest.symlink_to(src)
                done += 1
        stale = [dest for dest in stale_links[agent] if dest.is_symlink() and not dest.exists()]
        for dest in stale:
            dest.unlink()
            print(f"已清掉失效的软链  {dest}")
        print(f"{agent}：新链 {done} 个，原已链接 {kept_as_is} 个，清掉失效 {len(stale)} 个（{base}）")
    return 1 if refused else 0


def update() -> int:
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    print(f"拉取 {branch}")
    pulled = subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only"])
    if pulled.returncode:
        return pulled.returncode
    linked = link([])
    synced = subprocess.run([sys.executable, str(ROOT / "skills/setup-owner-stack/sync.py")]).returncode
    return linked or synced


def status(remove: bool = False) -> int:
    names = repo_skills()
    for agent, base in agent_dirs().items():
        if not base.is_dir():
            continue
        linked, other = [], []
        for name in names:
            dest = base / name
            if here(dest):
                linked.append(dest)
            elif dest.is_symlink():
                other.append(f"{name} 链到别处 {os.path.realpath(dest)}")
            elif dest.exists():
                other.append(f"{name} 是真实目录")
            else:
                other.append(f"{name} 没装")
        stale = [d for d in sorted(base.iterdir()) if here(d) and not d.exists()]
        if remove:
            for dest in linked + stale:
                dest.unlink()
            print(f"{agent}：已删除 {len(linked) + len(stale)} 个指向本克隆的软链（{base}）")
            continue
        print(f"{agent}：{len(linked)}/{len(names)} 链到本克隆，失效 {len(stale)} 个（{base}）")
        for line in other + [f"{d.name} 的软链已失效" for d in stale]:
            print(f"  {line}")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "patch":
        return rebuild_patch(args[1:])
    if args == ["check"]:
        return check()
    if len(args) == 3 and args[0] == "report":
        return report(args[1], args[2])
    if len(args) == 2 and args[0] == "merge":
        return merge(args[1])
    if args and args[0] == "link":
        return link(args[1:])
    if args == ["update"]:
        return update()
    if args == ["unlink"]:
        return status(remove=True)
    if args == ["status"]:
        return status()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
