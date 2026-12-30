"""PR 26 regressions at the command boundary. No access to the user's daemons."""

import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_managed

sys.path.insert(0, str(test_managed.SKILLS / 'setup-owner-stack/scripts'))
import dispatch
import dispatch_paseo as paseo
import dispatch_rex as rex


class Sandbox(unittest.TestCase):
    setUp = test_managed.Managed.setUp
    call = test_managed.Managed.call
    git = test_managed.Managed.git
    brief = test_managed.Managed.brief

    def run_dispatch(self, *args):
        opts = dispatch.arguments(list(map(str, args)))
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(io.StringIO()) as stdout:
            dispatch.run(opts, self.single)
        return stdout.getvalue()


class RexRecovery(Sandbox):
    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.first = self.brief('first')

    def launch(self, **fields):
        self.call('assign', self.first, '--at', self.tree, '--to', 'reader')
        self.job = next(self.home.glob('job-*'))
        self.change(**fields)

    def change(self, **fields):
        self.job.write_text(json.dumps(dict(json.loads(self.job.read_text()), **fields)))

    def test_moved_tree_remains_reserved(self):
        self.launch(status='running')
        moved = self.home / 'moved'
        self.git('worktree', 'move', self.tree, moved)
        self.call(
            'assign',
            self.brief('second', self.single),
            '--at',
            moved,
            '--to',
            'reader',
            cli=self.dispatch,
            ok=False,
        )
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def replace_tree(self):
        self.git('worktree', 'move', self.tree, self.home / 'moved')
        self.git('worktree', 'add', '-q', '--detach', self.tree)

    def test_other_worktree_at_same_path(self):
        self.launch()
        self.replace_tree()
        self.call('collect', self.first, ok=False)
        self.assertFalse(self.first.with_suffix('.json').exists())

    def test_show_identifies_replaced_checkout(self):
        self.launch()
        self.replace_tree()
        self.assertIn('待核实', self.call('show', 'upgrade'))

    def test_other_repo_at_same_path(self):
        self.launch()
        self.git('worktree', 'move', self.tree, self.home / 'moved')
        self.git('init', '-q', self.tree)
        self.git(
            '-C',
            self.tree,
            '-c',
            'user.name=t',
            '-c',
            'user.email=t@localhost',
            'commit',
            '--allow-empty',
            '-qm',
            'foreign',
        )
        self.call('collect', self.first, ok=False)
        self.assertFalse(self.first.with_suffix('.json').exists())

    def test_continue_after_replacement(self):
        self.launch()
        self.call('collect', self.first)
        self.replace_tree()
        self.call('assign', self.brief('fix'), '--continue', 'first', ok=False)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_authorized_repo_replaced_before_launch(self):
        self.hub.rename(self.home / 'original')
        subprocess.run(['git', 'clone', '-q', self.main, self.hub], env=self.env, check=True)
        self.call('assign', self.first, '--at', self.hub, '--to', 'reader', ok=False)
        self.assertFalse((self.home / 'creates').exists())

    def test_commit_in_same_checkout(self):
        self.launch()
        self.git(
            '-C',
            self.tree,
            '-c',
            'user.name=t',
            '-c',
            'user.email=t@localhost',
            'commit',
            '--allow-empty',
            '-qm',
            'implementation',
        )
        self.call('collect', self.first)
        self.assertEqual(
            json.loads(self.first.with_suffix('.json').read_text())['head'],
            self.git('-C', self.tree, 'rev-parse', 'HEAD'),
        )

    def test_cancelled_has_to_stop_before_releasing(self):
        self.launch(status='cancelled')
        more = ('assign', self.brief('next', self.single), '--at', self.tree, '--to', 'reader')
        self.call('collect', self.first, ok=False)
        self.call(*more, cli=self.dispatch, ok=False)
        (self.home / 'blocks').write_text('["block:p"]')
        self.change(block_id=None, pending_command_id='pending')
        self.call('collect', self.first, ok=False)
        self.call(*more, cli=self.dispatch, ok=False)
        self.change(pending_command_id=None)
        self.call('collect', self.first, ok=False)
        self.call('assign', self.brief('fix'), '--continue', 'first', ok=False)
        self.assertIn('cancelled', self.call('show', self.folder))
        self.call(*more, cli=self.dispatch)
        self.change(status='running')
        self.call('collect', self.folder, '--finish', ok=False)

    def test_cancelled_without_result_can_finish(self):
        self.launch(status='cancelled', block_id=None)
        (self.home / 'blocks').write_text('["block:p"]')
        self.call('collect', self.first, ok=False)
        self.call('collect', self.folder, '--finish')
        self.assertFalse(self.first.with_suffix('.json').exists())

    def test_finish_after_external_removal(self):
        self.launch()
        self.call('collect', self.first)
        (self.home / 'blocks').unlink()
        self.call('collect', self.folder, '--finish', ok=False)
        self.change(block_id=None)
        self.call('collect', self.folder, '--finish', INSTANCE='other', ok=False)
        for _ in range(2):
            self.call('collect', self.folder, '--finish')
        self.assertFalse((self.home / 'blocks').exists())

    def pane(self, change):
        self.launch(status='running', transport='pane')
        stub = self.home / 'rex-pack'
        stub.write_text(
            stub.read_text().replace(
                "    if op=='status':",
                f"""    if op=='wait':
        assert '--timeout' in args and '--close' not in args
        save('wait',arg('--timeout'))
        j=args[1]
        job=read(j)
        job.update({change})
        save(j,job)
        emit([job])
    if op=='status':""",
            )
        )

    def test_pane_wait_only_during_collect(self):
        self.pane("status='done'")
        self.call('show', self.folder)
        self.assertFalse((self.home / 'wait').exists())
        self.call('collect', self.first, '--wait', '2')
        self.assertTrue((self.home / 'wait').exists())

    def changed_wait(self, extra):
        self.pane("status='done'," + extra)
        self.call('collect', self.first, '--wait', '2', ok=False)
        self.assertTrue((self.home / 'wait').exists())
        self.assertFalse(self.first.with_suffix('.json').exists())

    def test_pane_rechecks_requests(self):
        self.changed_wait("requests=[dict(kind='approval')]")

    def test_pane_rechecks_pending(self):
        self.changed_wait("pending_command_id='more'")

    def test_pane_rechecks_round(self):
        self.changed_wait("command_id='other'")

    def test_pane_rejects_wrong_wait_round_even_after_status_changes_back(self):
        self.pane("status='done'")
        stub = self.home / 'rex-pack'
        stub.write_text(stub.read_text().replace('emit([job])', "emit([dict(job,command_id='other')])"))
        self.call('collect', self.first, '--wait', '2', ok=False)
        self.assertFalse(self.first.with_suffix('.json').exists())

    def test_preexisting_permission_does_not_wait(self):
        self.pane("status='done'")
        self.change(requests=[dict(kind='permission')])
        self.call('collect', self.first, '--wait', '2', ok=False)
        self.assertFalse((self.home / 'wait').exists())

    def pending_pane(self, status):
        self.pane("status='done'")
        self.change(status=status)
        stub = self.home / 'rex-pack'
        stub.write_text(
            stub.read_text().replace(
                'job=read(args[1])', "job=read(args[1]),requests=[],pane=dict(state=os.getenv('LIVE', 'blocked'))"
            )
        )

    def test_pane_resumes_wait_after_answer(self):
        self.pending_pane('blocked')
        self.call('collect', self.first, '--wait', '2', ok=False)
        self.assertFalse((self.home / 'wait').exists())
        self.call('collect', self.first, '--wait', '2', LIVE='idle')
        self.assertTrue((self.home / 'wait').exists())
        self.assertTrue(self.first.with_suffix('.json').exists())

    def test_pane_still_asking_overrides_done_ledger(self):
        self.pending_pane('done')
        self.call('collect', self.first, '--wait', '2', ok=False)
        self.assertFalse(self.first.with_suffix('.json').exists())


class Platform(Sandbox):
    def test_missing_command_does_not_bind(self):
        self.git('config', '--global', '--unset', 'ownerStack.platform')
        with (
            patch.object(rex, 'identity', side_effect=FileNotFoundError('rex')),
            patch.object(paseo, 'workers', return_value=[dict(id='p')]) as workers,
        ):
            with self.assertRaisesRegex(ValueError, 'rex|Rex'):
                self.run_dispatch('people', self.single)
            workers.assert_not_called()
            self.assertFalse(list((self.home / '.local/state/owner-stack/dispatch').glob('*.json')))
            self.assertIn('"p"', self.run_dispatch('people', self.single, '--platform', 'paseo'))

    def test_confirmed_unreachable_can_fall_back(self):
        self.git('config', '--global', '--unset', 'ownerStack.platform')
        with (
            patch.object(rex, 'identity', side_effect=ConnectionError()),
            patch.object(paseo, 'workers', return_value=[dict(id='p')]),
        ):
            self.assertIn('"p"', self.run_dispatch('people', self.single))


class PaseoRecovery(Sandbox):
    def setUp(self):
        super().setUp()
        self.dest = dict(serverId='srv', workspaceId='w', projectId='proj', cwd=str(self.main))
        self.snap = dict(
            **self.dest,
            id='agent',
            provider='codex',
            model='m',
            activeTurn=None,
            status='idle',
            attentionReason='finished',
            updatedAt='later',
            lastUserMessageAt='now',
        )
        self.logs = []
        self.creates = 0
        self.brief_file = self.brief('audit', self.single)
        self.receipt = self.single / 'audit.json'
        self.db = sqlite3.connect(self.home / 'paseo.db')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE timeline_scopes(id INTEGER,agent_id TEXT,subagent_id TEXT,active_segment_start_seq INTEGER);
            INSERT INTO timeline_scopes VALUES (1,'agent',NULL,0);
            CREATE TABLE timeline_rows(scope_id INTEGER,seq_start INTEGER,turn_id TEXT,retired_by INTEGER,item_type TEXT,row TEXT);
        """)
        for mock in [
            patch.object(paseo, 'endpoint', return_value=('srv', self.home, 123)),
            patch.object(paseo, 'workers', return_value=[dict(id='p', provider='codex', model='m')]),
            patch.object(paseo, 'workspace', return_value=self.dest),
            patch.object(paseo, 'tool', side_effect=self.tool),
            patch.object(paseo, 'cli', return_value=dict(agentId='agent', items=self.logs)),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def tool(self, name, **args):
        if name == 'create_agent':
            self.creates += 1
            if len(args['title'].encode('utf-16-le')) > 120:
                raise ValueError('Title must be 60 characters or fewer')
            self.snap['labels'] = args['labels']
            self.body = args['initialPrompt'].strip()
            return dict(**self.dest, agentId='agent', type='codex')
        if name == 'inspect_workspace':
            return self.dest
        if name == 'get_agent_status':
            return dict(status=self.snap['status'], snapshot=self.snap)
        if name == 'send_agent_prompt':
            self.body = args['prompt']
            return dict(success=True, deliveryStatus='queued', messageId='next')
        self.fail(name)

    def start(self, text='audit'):
        self.brief_file.write_text(text)
        self.run_dispatch('assign', self.brief_file, '--platform', 'paseo', '--at', self.main, '--to', 'p')

    def project(self, success=True, turn='first'):
        # Paseo 0.21.6 drops terminal events from logs. Only a successful turn stamps the footer.
        for item in [
            dict(type='user_message', text=self.body, messageId=turn),
            dict(type='assistant_message', text='OK' if success else 'Checking…', messageId='out-' + turn),
        ]:
            self.logs.append(item)
            row = dict(turnId=turn, item=item)
            if success and item['type'] == 'assistant_message':
                row['turnMetrics'] = [dict(type='model', value='m')]
            self.db.execute(
                'INSERT INTO timeline_rows VALUES (1,?,?,NULL,?,?)',
                (len(self.logs), turn, item['type'], json.dumps(row)),
            )
        self.db.commit()

    def test_interrupted_projection(self):
        self.start()
        self.project(False)
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.brief_file)
        self.assertFalse(self.receipt.exists())
        self.assertIn('待核实', self.run_dispatch('show', self.single))
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.single, '--finish')

    def test_read_before_collection(self):
        self.start()
        self.project()
        self.snap.update(attentionReason=None)
        self.run_dispatch('collect', self.brief_file)
        self.assertEqual(json.loads(self.receipt.read_text())['raw'], 'OK')

    def test_read_before_finish(self):
        self.start()
        self.project()
        self.run_dispatch('collect', self.brief_file)
        self.snap.update(attentionReason=None)
        self.run_dispatch('collect', self.single, '--finish')

    def test_first_trimmed_followup_verbatim(self):
        self.start('  audit\nbody\n')
        self.project()
        self.run_dispatch('collect', self.brief_file)
        self.snap.update(attentionReason=None)
        fix = self.brief('fix', self.single)
        fix.write_text('  follow\n')
        self.run_dispatch('assign', fix, '--continue', 'audit')
        self.assertEqual(self.body, '  follow\n')
        self.project(turn='next')
        self.run_dispatch('collect', fix)
        self.assertEqual(json.loads(fix.with_suffix('.json').read_text())['round'], 'next')

    def test_trim_does_not_cover_internal_edits(self):
        self.start('first\nsecond\n')
        self.body = 'first\nchanged'
        self.project()
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.brief_file)

    def test_earlier_turn_cannot_prove_current_turn(self):
        self.start()
        self.project()
        self.run_dispatch('collect', self.brief_file)
        fix = self.brief('fix', self.single)
        self.run_dispatch('assign', fix, '--continue', 'audit')
        self.project(False, turn='next')
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', fix)

    def test_completed_event_from_another_turn(self):
        self.start()
        self.project(False)
        self.logs[0]['turnId'] = 'original'
        self.logs[1]['turnId'] = 'original'
        self.logs.append(dict(type='turn_completed', turnId='other'))
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.brief_file)

    def test_business_and_background_state_after_collect(self):
        self.start()
        self.project()
        self.run_dispatch('collect', self.brief_file)
        receipt = json.loads(self.receipt.read_text())
        self.assertEqual(receipt['completion']['turn'], 'first')
        self.snap.update(backgroundWork={'count': 1})
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.single, '--finish')
        self.snap.pop('backgroundWork')
        self.logs.append(dict(type='user_message', messageId='later', text='more'))
        with self.assertRaises(ValueError):
            self.run_dispatch('collect', self.single, '--finish')

    def test_queue_normalization_keeps_actual_input(self):
        self.start('audit\n')
        self.project()
        self.run_dispatch('collect', self.brief_file)
        follow = self.brief('fix', self.single)
        follow.write_text('  two\nlines\n')
        self.run_dispatch('assign', follow, '--continue', 'audit')
        self.body = self.body.strip()
        self.project(turn='next')
        self.run_dispatch('collect', follow)
        self.assertEqual(json.loads(follow.with_suffix('.json').read_text())['delivered_input'], 'two\nlines')

    def test_unknown_delivery_keeps_writer(self):
        with patch.object(paseo, 'tool', side_effect=TimeoutError('lost')):
            with self.assertRaises(TimeoutError):
                self.start()
        retry = self.brief('retry', self.single)
        with self.assertRaisesRegex(ValueError, '仍占用'):
            self.run_dispatch('assign', retry, '--at', self.main, '--to', 'p')
        self.assertEqual(self.creates, 0)

    def test_bad_title_never_occupies_tree(self):
        long_file = self.brief('x' * 61, self.single)
        with self.assertRaises(ValueError):
            self.run_dispatch('assign', long_file, '--platform', 'paseo', '--at', self.main, '--to', 'p')
        self.start()
        self.assertEqual(self.creates, 1)


if __name__ == '__main__':
    unittest.main()
