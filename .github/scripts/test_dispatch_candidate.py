"""Check actual files at review time, independently of Git's normalized diff."""

import json
import subprocess
import unittest

import test_dispatch_isolation as isolation
from test_dispatch_recovery import Sandbox


class Candidate(Sandbox):
    seed = isolation.Worktrees.seed
    launch = isolation.Worktrees.launch
    destination = isolation.Worktrees.destination

    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.first = self.brief('first')
        self.second = self.brief('second', self.single)
        self.script = self.tree / 'verify.sh'
        self.script.write_bytes(b'#!/bin/sh\necho OK\n')
        self.script.chmod(0o755)
        (self.tree / '.gitattributes').write_text('*.sh text eol=lf\n')
        self.git('-C', self.tree, 'add', '.')
        self.git('-C', self.tree, '-c', 'user.name=t', '-c', 'user.email=t@localhost', 'commit', '-qm', 'candidate')
        self.head = self.git('-C', self.tree, 'rev-parse', 'HEAD')
        self.git('config', 'core.filemode', 'false')

    def execute(self, path):
        return subprocess.check_output([path], env=self.env, cwd=path.parent, timeout=5)

    def drift(self):
        self.call('collect', self.second, cli=self.dispatch)
        return json.loads(self.second.with_suffix('.json').read_text())['candidate_changed']

    def test_first_review_detects_lost_execute_permission(self):
        self.launch('--review', self.head)
        self.assertEqual(self.execute(self.script), b'OK\n')
        self.script.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.execute(self.script)
        self.assertTrue(self.drift())

    def test_handoff_refuses_conversion_before_sending(self):
        self.seed()
        self.script.write_bytes(self.script.read_bytes().replace(b'\n', b'\r\n'))
        self.assertEqual(self.git('-C', self.tree, 'diff'), '')
        with self.assertRaises(OSError):
            self.execute(self.script)
        self.assertIn('候选', self.launch('--review', self.head, ok=False))
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def check_delivery(self, side):
        self.seed()
        self.launch('--review', self.head)
        copy = self.destination() / self.script.name
        self.assertNotEqual(copy, self.script)
        self.assertEqual(self.execute(copy), b'OK\n')
        if side:
            changed = self.script if side == 'source' else copy
            changed.write_bytes(changed.read_bytes().replace(b'\n', b'\r\n'))
            with self.assertRaises(OSError):
                self.execute(changed)
        self.assertEqual(self.drift(), bool(side))

    def test_original_changes(self):
        self.check_delivery('source')

    def test_copy_changes(self):
        self.check_delivery('copy')

    def change_during_cleanup(self, source):
        self.seed()
        self.launch('--review', self.head)
        path = self.script if source else self.destination() / self.script.name
        stub = self.home / 'rex-pack'
        stub.write_text(stub.read_text().replace(
            "    if op=='cleanup':",
            f"    if op=='cleanup':\n        Path({str(path)!r}).chmod(0o644)",
        ))
        drift = self.drift()
        with self.assertRaises(PermissionError):
            self.execute(path)
        self.assertTrue(drift)

    def test_source_changes_while_closing(self):
        self.change_during_cleanup(True)

    def test_worker_changes_while_closing(self):
        self.change_during_cleanup(False)

    def test_unchanged(self):
        self.check_delivery(None)


if __name__ == '__main__':
    unittest.main()
