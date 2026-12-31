"""Run real Git checkouts with isolated Rex/Paseo transports, including post-check wakeups."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_dispatch_evidence as evidence
from test_dispatch_recovery import dispatch, paseo

resolve_workspace = paseo.workspace


class Worktrees(evidence.recovery.Sandbox):
    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.first = self.brief('first')
        self.second = self.brief('second', self.single)

    def seed(self):
        self.call('assign', self.first, '--at', self.tree, '--to', 'reader')
        self.call('collect', self.first)

    def launch(self, *args, **env):
        return self.call(
            'assign', self.second, '--at', self.tree, '--to', 'reader', *args, cli=self.dispatch, **env
        )

    def destination(self):
        events = [json.loads(line) for line in (self.home / 'ledger').read_text().splitlines()]
        return Path(events[-1]['path'])

    def test_late_wake_writes_two_distinct_files_and_indexes(self):
        self.seed()
        old = subprocess.Popen(
            [sys.executable, '-c', "input(); open('answer', 'w').write('old')"],
            cwd=self.tree,
            env=self.env,
            stdin=subprocess.PIPE,
            text=True,
        )
        try:
            self.launch()
            new = self.destination()
            (new / 'answer').write_text('new')
            old.communicate('wake\n', timeout=10)
            self.assertEqual(old.returncode, 0)
            self.assertEqual((self.tree / 'answer').read_text(), 'old')
            self.assertEqual((new / 'answer').read_text(), 'new')
            self.git('-C', new, 'add', 'answer')
            self.assertEqual(self.git('-C', self.tree, 'status', '--porcelain'), '?? answer')
            self.assertEqual(self.git('-C', new, 'status', '--porcelain'), 'A  answer')
        finally:
            if old.poll() is None:
                old.kill()
                old.wait()

    def test_receipt_continue_and_finish_keep_the_new_checkout(self):
        self.seed()
        out = self.launch()
        new = self.destination()
        self.assertNotEqual(new, self.tree)
        self.assertIn(str(new), out)
        self.git(
            '-C',
            new,
            '-c',
            'user.name=t',
            '-c',
            'user.email=t@localhost',
            'commit',
            '--allow-empty',
            '-qm',
            'new',
        )
        self.call('collect', self.second, cli=self.dispatch)
        saved = json.loads(self.second.with_suffix('.json').read_text())
        self.assertEqual(saved['cwd'], str(new))
        self.assertEqual(saved['head'], self.git('-C', new, 'rev-parse', 'HEAD'))
        self.assertNotEqual(saved['head'], self.git('-C', self.tree, 'rev-parse', 'HEAD'))
        self.assertIn(str(new), self.call('show', self.single, cli=self.dispatch))
        fix = self.brief('fix', self.single)
        self.call('assign', fix, '--continue', 'second', cli=self.dispatch)
        self.assertEqual(self.destination(), new)
        self.call('collect', fix, cli=self.dispatch)
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.assertTrue(new.is_dir())

    def test_dirty_snapshot_is_preserved_without_hardlinks(self):
        self.seed()
        (self.tree / 'file').write_text('index')
        self.git('-C', self.tree, 'add', 'file')
        (self.tree / 'file').write_text('work')
        (self.tree / 'local').write_bytes(b'\0hello')
        (self.tree / 'local').chmod(0o700)
        (self.tree / 'link').symlink_to('local')
        self.launch()
        new = self.destination()
        self.assertFalse((self.tree / 'file').samefile(new / 'file'))
        self.assertFalse((self.tree / 'local').samefile(new / 'local'))
        self.assertEqual((new / 'file').read_text(), 'work')
        self.assertEqual(self.git('-C', new, 'show', ':file'), 'index')
        self.assertEqual((new / 'link').read_bytes(), b'\0hello')
        self.assertEqual(dispatch.snapshot(new), dispatch.snapshot(self.tree))

    def test_finished_record_and_reinitialized_batch_do_not_free_checkout(self):
        self.seed()
        self.call('collect', self.folder, '--finish')
        self.folder.rename(self.home / "archived")
        self.call('start', 'upgrade', '--repo', self.hub)
        self.launch()
        self.assertNotEqual(self.destination(), self.tree)

    def test_move_does_not_defeat_isolation(self):
        self.seed()
        moved = self.home / 'relocated'
        self.git('worktree', 'move', self.tree, moved)
        self.tree = moved
        self.launch()
        self.assertNotEqual(self.destination(), moved)

    def test_unconfirmed_launch_keeps_isolated_checkout_for_reconciliation(self):
        self.seed()
        self.launch(LOST='1', ok=False)
        new = self.destination()
        self.assertNotEqual(new, self.tree)
        self.launch(ok=False)
        self.call('collect', self.second, cli=self.dispatch)
        self.assertEqual(json.loads(self.second.with_suffix('.json').read_text())['cwd'], str(new))
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 2)

    def test_link_into_old_checkout_refuses_new_worker(self):
        self.seed()
        (self.tree / 'shared').symlink_to(self.tree / 'answer')
        self.launch(ok=False)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_shared_git_index_refuses_new_worker(self):
        self.seed()
        index = self.git('-C', self.tree, 'rev-parse', '--path-format=absolute', '--git-path', 'index')
        result = self.launch(ok=False, GIT_INDEX_FILE=index)
        self.assertIn('GIT_INDEX_FILE', result)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_review_monitors_source_and_isolated_candidate(self):
        self.seed()
        self.launch('--review', self.git('rev-parse', 'HEAD'))
        self.assertNotEqual(self.destination(), self.tree)
        (self.tree / 'changed').write_text('late')
        self.call('collect', self.second, cli=self.dispatch)
        self.assertTrue(json.loads(self.second.with_suffix('.json').read_text())['candidate_changed'])


class PaseoPlacement(unittest.TestCase):
    def setUp(self):
        self.c = evidence.PaseoEvidence()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()
        self.p = self.c.p
        self.c.answer(['OK'], 'OK')
        self.c.collect()
        self.workspaces = {'w': self.p.dest}
        self.mismatch = False
        self.launches = []
        for mock in (
            patch.object(paseo, 'workspace', resolve_workspace),
            patch.object(paseo, 'tool', side_effect=self.tool),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def tool(self, method, **args):
        if method == 'list_workspaces':
            return {'hasMore': False, 'workspaces': list(self.workspaces.values())}
        if method == 'inspect_workspace':
            return self.workspaces[args['workspaceId']]
        if method == 'create_workspace':
            self.assertEqual(args['projectId'], 'proj')
            self.assertEqual(args['isolation'], 'local')
            path = Path(args['path'])
            self.assertTrue((path / '.git').is_file())
            key = 'w' if self.mismatch == 'same_id' else 'new'
            self.workspaces[key] = dict(self.p.dest, workspaceId=key, cwd=str(path))
            return self.p.dest if self.mismatch == 'wrong_path' else self.workspaces[key]
        if method == 'create_agent':
            target = self.workspaces[args['workspaceId']]
            self.launches.append(target['cwd'])
            return dict(target, agentId='second', type='codex')
        return self.p.tool(method, **args)

    def test_new_paseo_agent_uses_its_own_registered_workspace(self):
        self.c.retry()
        self.assertNotEqual(self.launches, [str(self.p.main)])
        self.assertEqual(self.launches, [self.workspaces['new']['cwd']])
        self.assertEqual(dispatch.main_checkout(self.launches[0]), str(self.p.main))

    def test_reused_workspace_id_cannot_start_a_second_agent(self):
        self.mismatch = 'same_id'
        with self.assertRaises(ValueError):
            self.c.retry()
        self.assertEqual(self.launches, [])

    def test_inconsistent_workspace_response_never_starts_worker(self):
        self.mismatch = 'wrong_path'
        with self.assertRaises(ValueError):
            self.c.retry()
        self.assertEqual(self.launches, [])


if __name__ == '__main__':
    unittest.main()
