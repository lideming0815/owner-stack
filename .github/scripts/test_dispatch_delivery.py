"""Interruptions before send, ambiguous delivery and competing Paseo inputs."""

import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import test_dispatch_evidence as evidence
from test_dispatch_recovery import Sandbox, dispatch, paseo, rex


class RexPreparation(Sandbox):
    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.first = self.brief('first', self.single)
        self.args = ('--at', self.tree, '--to', 'reader')

    def launches(self):
        return (self.home / 'ledger').read_text().splitlines()

    def records(self):
        root = self.home / '.local/state/owner-stack/dispatch'
        return {p: p.read_bytes() for p in root.glob('*.json')}

    def interrupt(self, brief, *args):
        with (
            patch.object(rex, 'prepare', side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_dispatch('assign', brief, *args)

    def recover(self, brief):
        before = self.records()
        events = self.launches()
        shown = self.call('show', brief, cli=self.dispatch)
        self.assertEqual(before, self.records())
        self.assertIn('准备', shown)
        self.assertNotIn("'place'", shown)
        for _ in range(2):
            error = self.call('collect', brief, cli=self.dispatch, ok=False)
            self.assertIn('未启动', error)
        self.assertFalse(brief.with_suffix('.json').exists())
        self.assertEqual(events, self.launches())

    def test_interrupted_after_position_created_before_launch(self):
        prepare = rex.prepare

        def cut(*args):
            prepare(*args)
            raise KeyboardInterrupt

        with patch.object(rex, 'prepare', cut), self.assertRaises(KeyboardInterrupt):
            self.run_dispatch('assign', self.first, *self.args)
        self.assertFalse(self.launches())
        self.recover(self.first)
        self.assertTrue((self.home / 'blocks').exists())
        self.call('collect', self.single, '--finish', cli=self.dispatch)

    def test_first_without_place(self):
        self.interrupt(self.first, *self.args)
        self.assertFalse(self.launches())
        self.call('assign', self.brief('busy'), *self.args, ok=False)
        self.recover(self.first)
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.call('assign', self.brief('again'), *self.args)
        self.assertEqual(len(self.launches()), 1)

    def test_interrupted_worktree_add_keeps_copy_and_releases_original(self):
        seed = self.brief('seed')
        self.call('assign', seed, *self.args)
        self.call('collect', seed)
        isolate = dispatch.store.isolate
        copies = []

        def cut(row, *args):
            isolate(row, *args)
            copies.append(Path(row['cwd']))
            raise KeyboardInterrupt

        with patch.object(dispatch.store, 'isolate', cut), self.assertRaises(KeyboardInterrupt):
            self.run_dispatch('assign', self.first, *self.args)
        self.assertEqual(len(self.launches()), 1)
        self.recover(self.first)
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.call('assign', self.brief('again'), *self.args)
        self.assertTrue(copies[0].is_dir())
        self.assertNotIn(Path(json.loads(self.launches()[-1])['path']), (self.tree, copies[0]))
        self.assertEqual(len(self.launches()), 2)

    def test_persisted_copy_with_existing_place(self):
        self.run_dispatch('assign', self.first, *self.args)
        self.run_dispatch('collect', self.first)
        other = self.brief('other', self.single)
        self.interrupt(other, *self.args)
        with patch.dict(os.environ, self.env, clear=True):
            path = dispatch.store.location(self.single)
        row = json.loads(path.read_text())['tasks']['other']
        self.assertNotIn('preparing', row)
        copy = Path(row['cwd'])
        self.assertNotEqual(copy, self.tree)
        self.recover(other)
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.assertTrue(copy.is_dir())
        self.assertEqual(len(self.launches()), 1)

    def test_interrupted_continuation_can_be_explicitly_retried(self):
        self.run_dispatch('assign', self.first, *self.args)
        self.run_dispatch('collect', self.first)
        skipped = self.brief('skipped', self.single)
        self.interrupt(skipped, '--continue', 'first')
        self.recover(skipped)
        fix = self.brief('fix', self.single)
        self.run_dispatch('assign', fix, '--continue', 'first')
        self.run_dispatch('collect', fix)
        self.run_dispatch('collect', self.single, '--finish')
        self.assertEqual(len(self.launches()), 2)

    def test_sent_continuation_lost_response_must_stay_reserved(self):
        self.run_dispatch('assign', self.first, *self.args)
        self.run_dispatch('collect', self.first)
        fix = self.brief('fix', self.single)
        self.call('assign', fix, '--continue', 'first', cli=self.dispatch, LOST='1', ok=False)
        error = self.call('collect', fix, cli=self.dispatch, ok=False)
        self.assertIn('续发结果不明', error)
        self.call('collect', self.single, '--finish', cli=self.dispatch, ok=False)
        self.call('assign', self.brief('again'), *self.args, ok=False)
        self.assertEqual(len(self.launches()), 2)


class PaseoDelivery(unittest.TestCase):
    def setUp(self):
        self.e = evidence.PaseoEvidence()
        self.addCleanup(self.e.doCleanups)
        self.e.setUp()
        self.p = self.e.p
        self.e.answer(['OK'], 'OK')
        self.e.collect()
        self.fix = self.p.brief('fix', self.p.single)
        self.fix.write_text('继续')
        self.sends = []
        transport = patch.object(paseo, 'tool', side_effect=self.transport)
        transport.start()
        self.addCleanup(transport.stop)

    def transport(self, method, **kwargs):
        if method == 'send_agent_prompt':
            self.sends.append(kwargs['prompt'])
            if hasattr(self, 'reply'):
                if self.reply is None:
                    raise TimeoutError('no delivery response')
                return self.reply
        return self.p.tool(method, **kwargs)

    def tasks(self):
        with patch.dict(os.environ, self.p.env, clear=True):
            return dispatch.store.read(dispatch.store.location(self.p.single))['tasks']

    def follow(self):
        self.p.run_dispatch('assign', self.fix, '--continue', 'audit')

    def test_preparation_does_not_hide_prior_writer(self):
        with (
            patch.object(paseo, 'prepare', side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.follow()
        with self.assertRaisesRegex(ValueError, '未启动'):
            self.p.run_dispatch('collect', self.fix)
        self.p.snap.update(activeTurn={'id': 'resumed'})
        with self.assertRaises(ValueError):
            self.e.retry()
        with self.assertRaises(ValueError):
            self.e.finish()
        self.assertEqual(self.p.creates, 1)
        self.p.snap.update(activeTurn=None)
        self.e.finish()
        self.assertFalse(self.sends)

    def send(self, reply):
        self.reply = reply
        if reply is None:
            with self.assertRaises(TimeoutError):
                self.follow()
        else:
            self.follow()

    def result(self, message, failed):
        prompt = {'type': 'user_message', 'text': '继续', 'messageId': message}
        self.e.store(3, prompt, 'turn2')
        self.p.logs.append(prompt)
        if failed:
            answer = {'type': 'assistant_message', 'text': '[System Error] quota'}
            self.p.snap.update(
                status='error', lastError='quota', pendingPermissions=[], attentionReason='error'
            )
        else:
            answer = {'type': 'assistant_message', 'text': 'report', 'messageId': 'answer2'}
        self.e.db.execute('INSERT INTO timeline_text VALUES (1,4,4,?)', (json.dumps(answer['text']),))
        self.e.store(
            4,
            dict(answer, text=''),
            'turn2',
            sourceSeqRanges=[{'startSeq': 4, 'endSeq': 4}],
            turnMetrics=None if failed else [{'label': 'Model', 'value': 'm'}],
        )
        self.p.logs.append(answer)

    def reject_external(self, failed):
        self.result('external', failed)
        with self.assertRaises(ValueError):
            self.p.run_dispatch('collect', self.fix)
        self.assertFalse(self.fix.with_suffix('.json').exists())
        self.assertNotIn('stopped', self.tasks()['fix'])
        with self.assertRaises(ValueError):
            self.e.finish()
        with self.assertRaises(ValueError):
            self.e.retry()
        self.assertEqual(self.p.creates, 1)
        self.assertEqual(self.sends, ['继续'])

    def test_timeout_foreign_success(self):
        self.send(None)
        self.reject_external(False)

    def test_timeout_foreign_failure(self):
        self.send(None)
        self.reject_external(True)

    def test_unconfirmed_legacy_followup_cannot_adopt_history(self):
        self.send(None)
        with patch.dict(os.environ, self.p.env, clear=True):
            path = dispatch.store.location(self.p.single)
            state = dispatch.store.read(path)
            state['tasks']['fix'].pop('delivery', None)
            dispatch.store.write(path, state)
        self.reject_external(False)

    def test_queued_foreign_failure(self):
        self.follow()
        self.reject_external(True)

    def test_queued_own_failure(self):
        self.follow()
        self.result('next', True)
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.p.run_dispatch('collect', self.fix)
        self.assertEqual(self.tasks()['fix']['stopped']['input'], 'next')
        self.e.finish()

    def test_direct_start_acknowledged(self):
        self.send({'success': True, 'disposition': 'turn_started'})
        self.result('next', False)
        self.p.run_dispatch('collect', self.fix)
        self.assertEqual(json.loads(self.fix.with_suffix('.json').read_text())['round'], 'next')
        self.e.finish()

    def test_queue_without_id_is_not_a_direct_start(self):
        with self.assertRaises(ValueError):
            self.send({'success': True, 'deliveryStatus': 'queued', 'disposition': 'turn_started'})
        self.reject_external(False)

    def test_direct_start_wrong_message(self):
        self.send({'success': True, 'disposition': 'turn_started', 'messageId': 'next'})
        self.reject_external(False)


class RexLaunchHistory(Sandbox):
    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.blocks = self.home / 'blocks'
        self.blocks.write_text('["block:p"]')
        self.ledger = self.home / 'ledger'
        self.place = ('--session', 'session:s', '--block', 'block:p')
        self.args = ('--at', self.tree, '--to', 'reader', *self.place)
        # The client dies before the server sees launch. All reads still use the fixture.
        shim = self.home / 'unavailable'
        shim.mkdir()
        command = shim / 'rex-pack'
        command.write_text('#!/bin/sh\nif [ "$1" = launch ]; then exit 124; fi\nexec "$HOME/rex-pack" "$@"\n')
        command.chmod(0o700)
        self.unavailable = f'{shim}:{self.env["PATH"]}'

    def seed_external(self, brief):
        subprocess.run(
            [self.home / 'rex-pack', 'launch', *self.place, '-w', 'reader', '-d', self.tree, '-f', brief],
            env=self.env,
            capture_output=True,
            check=True,
            timeout=10,
        )
        return json.loads(self.ledger.read_text())

    def reject_history(self, brief, cli):
        before = self.blocks.read_bytes()
        error = self.call('collect', brief, cli=cli, ok=False)
        self.assertIn('无法唯一找回', error)
        self.assertFalse(brief.with_suffix('.json').exists())
        self.call('collect', brief.parent, '--finish', cli=cli, ok=False)
        self.call('assign', self.brief('other', brief.parent), *self.args, cli=cli, ok=False)
        self.assertEqual(self.blocks.read_bytes(), before)
        self.assertEqual(len(self.ledger.read_text().splitlines()), 1)

    def test_owner_cannot_take_a_borrowed_positions_old_job(self):
        brief = self.brief('audit')
        self.seed_external(brief)
        self.call('assign', brief, *self.args, PATH=self.unavailable, ok=False)
        self.reject_history(brief, self.batch)

    def test_standalone_cannot_take_a_borrowed_positions_old_job(self):
        brief = self.brief('audit', self.single)
        self.seed_external(brief)
        self.call('assign', brief, *self.args, cli=self.dispatch, PATH=self.unavailable, ok=False)
        self.reject_history(brief, self.dispatch)

    def test_launch_already_in_progress_cannot_be_adopted_when_it_finishes(self):
        brief = self.brief('audit')
        event = self.seed_external(brief)
        event['id'] = 42
        self.ledger.write_text(
            json.dumps({'op': 'job.launch', 'id': 42, 'path': str(self.tree), 'outcome': None})
        )
        self.call('assign', brief, *self.args, PATH=self.unavailable, ok=False)
        self.ledger.write_text(json.dumps(event))
        self.reject_history(brief, self.batch)

    def test_external_launch_after_attempt_is_not_ours(self):
        brief = self.brief('audit')
        self.call('assign', brief, *self.args, PATH=self.unavailable, ok=False)
        event = self.seed_external(brief)
        job = self.home / event['job_id']
        job.write_text(json.dumps(dict(json.loads(job.read_text()), label=brief.stem)))
        before = self.blocks.read_bytes()
        self.call('collect', brief, ok=False)
        self.assertFalse(brief.with_suffix('.json').exists())
        self.call('collect', brief.parent, '--finish', ok=False)
        self.assertEqual(self.blocks.read_bytes(), before)

    def test_launch_label_survives_lost_response(self):
        brief = self.brief('audit')
        shim = self.home / 'trace'
        shim.mkdir()
        command = shim / 'rex-pack'
        command.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = launch ]; then printf "%s\\n" "$@" > "$HOME/args"; fi\n'
            'exec "$HOME/rex-pack" "$@"\n'
        )
        command.chmod(0o700)
        self.call('assign', brief, *self.args, PATH=f'{shim}:{self.env["PATH"]}', LOST='1', ok=False)
        args = (self.home / 'args').read_text().splitlines()
        label = args[args.index('--label') + 1]
        self.assertIn(brief.stem, label)
        self.assertNotEqual(brief.stem, label)
        job = self.home / json.loads(self.ledger.read_text())['job_id']
        job.write_text(json.dumps(dict(json.loads(job.read_text()), label=label)))
        self.call('collect', brief)
        self.call('collect', self.folder, '--finish')
        self.assertEqual(json.loads(self.blocks.read_text()), ['block:p'])

    def test_new_launch_found_after_lost_response_despite_old_match(self):
        brief = self.brief('audit', self.single)
        old = self.seed_external(brief)
        before = self.blocks.read_bytes()
        self.call('assign', brief, *self.args, cli=self.dispatch, LOST='1', ok=False)
        self.call('collect', brief, cli=self.dispatch)
        receipt = json.loads(brief.with_suffix('.json').read_text())
        events = self.ledger.read_text().splitlines()
        self.assertEqual(len(events), 2)
        self.assertNotEqual(receipt['task'], old['job_id'])
        self.assertEqual(receipt['task'], json.loads(events[1])['job_id'])
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.assertEqual(self.blocks.read_bytes(), before)

    def remove_baseline(self, brief):
        with patch.dict(os.environ, self.env, clear=True):
            path = dispatch.store.location(brief.parent)
            state = dispatch.store.read(path)
            row = state['tasks'][brief.stem]
            row.pop('launch_baseline', None)
            row.pop('verified', None)
            dispatch.store.write(path, state)

    def test_legacy_without_task_or_baseline_keeps_reservation(self):
        brief = self.brief('audit')
        self.seed_external(brief)
        self.call('assign', brief, *self.args, PATH=self.unavailable, ok=False)
        self.remove_baseline(brief)
        self.reject_history(brief, self.batch)

    def test_legacy_job_and_command_still_verify_without_baseline(self):
        brief = self.brief('audit')
        self.call('assign', brief, *self.args)
        self.remove_baseline(brief)
        self.call('collect', brief)
        self.call('collect', self.folder, '--finish')
        self.assertEqual(json.loads(self.blocks.read_text()), ['block:p'])


if __name__ == '__main__':
    unittest.main()
