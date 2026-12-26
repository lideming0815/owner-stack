"""在临时克隆验证实际交付内容及上游同步，不改开发者的分支或安装。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ENTRY = "skills/swarm/SKILL.md"
GUIDE = "skills/poteto-mode/references/delegation.md"


class DelegationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org")
        self.git("clone", "-q", "--local", "--no-hardlinks", str(ROOT), ".")
        self.base = self.git("-C", str(ROOT), "merge-base", "HEAD", "origin/pstack")
        self.git("update-ref", "refs/remotes/origin/pstack", self.base)

    def git(self, *args):
        return subprocess.check_output(["git", *args], env=self.env, cwd=self.repo, text=True).strip()

    def stack(self, *args, success=True):
        p = subprocess.run([sys.executable, ".github/scripts/stack.py", *args],
                           cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_install(self):
        dirs = (".codex/skills", ".claude/skills", ".pi/agent/skills", ".gemini/skills", ".gemini/config/skills")
        for d in dirs:
            (self.home / d).mkdir(parents=True)
        self.stack("link")
        for d in dirs:
            entry = self.home / d / "swarm/SKILL.md"
            self.assertTrue(entry.is_file())
            self.assertTrue((entry.parent / "../poteto-mode/references/delegation.md").is_file())
        for name in ("poteto-mode", "arena", "swarm", "interrogate"):
            text = (self.repo / "skills" / name / "SKILL.md").read_text()
            self.assertIn("references/delegation.md", text)
            self.assertNotRegex(text, "setup-pstack|pstack-models|claude-opus")

    def test_nested_dispatch(self):
        self.assertIn("继续派单前先读本页", (self.repo / GUIDE).read_text())
        for name in ("maintain-verification-skill", "how", "recall", "no-comments"):
            self.assertIn("references/delegation.md", (self.repo / "skills" / name / "SKILL.md").read_text())

    def test_guide_links(self):
        entry = self.repo / "skills/how/SKILL.md"
        entry.write_text(entry.read_text().replace("delegation.md", "delegation.md.x"))
        self.stack("patch")
        self.assertIn("调度引用错误", self.stack("check", success=False))
        self.git("restore", "skills/how/SKILL.md", ".github/upstream-patches/delegation.patch")
        with (self.repo / GUIDE).open("a") as f:
            f.write("\n[Background](https://example.org/delegation.md)\n")
        self.stack("check")

    def test_patch_scope(self):
        other = self.repo / "skills/tdd/SKILL.md"
        other.write_text(other.read_text() + "\nUnrelated edit.\n")
        self.stack("patch")
        self.assertIn("skills/tdd/SKILL.md", self.stack("check", success=False))

    def test_metadata(self):
        entry = self.repo / ENTRY
        entry.write_text(entry.read_text().replace("name: swarm", "name: renamed"))
        self.stack("patch")
        self.assertIn(ENTRY, self.stack("check", success=False))

    def test_pending_merge(self):
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("commit", "--allow-empty", "-qm", "pending")
        pending = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "-qm", "intended")
        target = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", head)
        self.git("merge", "--no-ff", "--no-commit", pending)
        self.stack("merge", target, success=False)
        self.assertEqual(head, self.git("rev-parse", "HEAD"))
        self.assertEqual(pending, self.git("rev-parse", "MERGE_HEAD"))

    def test_same_file_drift(self):
        self.stack("check")
        f = self.repo / ENTRY
        f.write_text(f.read_text() + "\nUnrelated change.\n")
        self.assertIn(ENTRY, self.stack("check", success=False))

    def test_missing_guide(self):
        (self.repo / GUIDE).unlink(missing_ok=True)
        self.assertIn("delegation.md", self.stack("check", success=False))

    def test_obsolete_rule(self):
        with (self.repo / GUIDE).open("a") as f:
            f.write("\nRead pstack-models.md.\n")
        self.assertIn("pstack-models", self.stack("check", success=False))

    def upstream(self, path, change):
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", self.base)
        file = self.repo / path
        file.write_text(change(file.read_text()))
        self.git("commit", "-qam", "upstream")
        self.git("update-ref", "refs/remotes/origin/pstack", "HEAD")
        self.git("checkout", "-q", "--detach", head)
        return head

    def test_upstream(self):
        self.upstream(ENTRY, lambda s: s + "\nNew reporting rule.\n")
        self.stack("check")
        section = self.stack("report", self.base, "origin/pstack").split(
            "### 克制改动的上游文件")[1].split("###")[0]
        self.assertIn(ENTRY, section)
        self.stack("merge", "origin/pstack")
        self.stack("check")
        content = (self.repo / ENTRY).read_text()
        self.assertIn("New reporting rule.", content)
        self.assertIn("references/delegation.md", content)
        self.assertEqual(self.git("rev-parse", "HEAD^2"), self.git("rev-parse", "origin/pstack"))

    def test_changed_instruction(self):
        head = self.upstream(ENTRY, lambda s: s.replace("swarm workers", "revised workers"))
        self.assertIn(ENTRY, self.stack("merge", "origin/pstack", success=False))
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertFalse((self.repo / ".git/MERGE_HEAD").exists())


if __name__ == "__main__":
    unittest.main()
