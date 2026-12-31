"""Adversarial handoffs across Owner and Poteto using isolated real Git trees and SQLite."""

import json
import unittest

import test_dispatch_recovery as recovery


class RexEvidence(recovery.Sandbox):
    def setUp(self):
        super().setUp()
        self.call('start', 'upgrade', '--repo', self.hub)
        self.a, self.b = self.brief('a'), self.brief('b')
        self.call('assign', self.a, '--at', self.tree, '--to', 'reader')
        self.job = next(self.home.glob('job-*'))
        cli = self.home / 'rex-pack'
        # The job ledger and the live worker are independent. Wake on a specific native call.
        cli.write_text(
            cli.read_text().replace(
                "    if op=='status': emit(dict(job=read(args[1])))",
                """    if op in ('result','cleanup') and os.getenv('WAKE') == op:
        save('live','working')
    if op=='status':
        job=read(args[1])
        emit(dict(job=job,requests=job.get('requests',[]),pane=dict(state=read('live'))))""",
            )
        )
        self.live('idle')

    def change(self, **fields):
        self.job.write_text(json.dumps(dict(json.loads(self.job.read_text()), **fields)))

    def live(self, value):
        (self.home / 'live').write_text(json.dumps(value))

    def other_writer(self, ok):
        self.call(
            'assign',
            self.brief('other', self.single),
            '--at',
            self.tree,
            '--to',
            'reader',
            cli=self.dispatch,
            ok=ok,
        )
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 2 if ok else 1)

    def wake(self, phase):
        self.change(transport='pane')
        if phase == 'before':
            self.live('working')
        self.call('collect', self.a, '--wait', '2', WAKE=phase, ok=False)
        self.assertFalse(self.a.with_suffix('.json').exists())
        self.assertIn('窗格', self.call('show', self.folder))
        self.other_writer(False)
        self.live('idle')
        self.call('collect', self.a)
        self.other_writer(True)

    def test_active_before_read(self):
        self.wake('before')

    def test_wake_during_result(self):
        self.wake('result')

    def test_wake_during_fold(self):
        self.wake('cleanup')

    def test_wake_after_receipt_before_next_writer(self):
        self.change(transport='pane')
        self.call('collect', self.a)
        self.live('working')
        self.other_writer(False)
        self.live('idle')
        self.other_writer(True)

    def test_pre_upgrade_receipt_with_retained_block(self):
        self.change(transport='pane')
        self.call('collect', self.a)
        path = next((self.home / '.local/state/owner-stack/dispatch').glob('*.json'))
        state = json.loads(path.read_text())
        state['tasks']['a'].pop('open_pane', None)
        path.write_text(json.dumps(state))
        self.live('working')
        self.assertIn('待核实', self.call('show', self.folder))
        self.other_writer(False)

    def test_live_writer_despite_cleared_block_field(self):
        self.change(transport='pane', block_id=None)
        self.live('working')
        self.call('collect', self.a, ok=False)
        self.other_writer(False)

    def test_cancelled_ledger_cannot_override_live_writer(self):
        self.change(transport='pane', block_id=None, status='cancelled')
        self.live('working')
        self.call('collect', self.a, ok=False)
        self.other_writer(False)

    def test_unknown_pane_state(self):
        self.change(transport='pane')
        self.live(None)
        self.call('collect', self.a, ok=False)

    def pair(self, **fields):
        self.change(
            **dict(
                dict(transport='host', status='waiting', wait_reason='usage_limit', requests=[], detail='limit'),
                **fields,
            )
        )
        self.call('assign', self.b, '--at', self.main, '--to', 'reader')

    def test_directory_skips_auto_wait(self):
        self.pair()
        self.assertIn('limit', self.call('collect', self.a, ok=False))
        self.call('collect', self.folder, '--wait', '2')
        self.assertTrue(self.b.with_suffix('.json').exists())
        self.assertFalse(self.a.with_suffix('.json').exists())
        self.assertIn('limit', self.call('collect', self.folder, ok=False))

    def test_directory_collects_first_when_second_waits(self):
        self.pair()
        second = next(p for p in self.home.glob('job-*') if p != self.job)
        second.write_text(
            json.dumps(
                dict(
                    json.loads(second.read_text()),
                    transport='host',
                    status='waiting',
                    wait_reason='usage_limit',
                    requests=[],
                )
            )
        )
        self.change(status='done', wait_reason=None)
        self.call('collect', self.folder, '--wait', '2')
        self.assertTrue(self.a.with_suffix('.json').exists())
        self.assertFalse(self.b.with_suffix('.json').exists())

    def test_human_or_unverified_wait_still_blocks(self):
        self.pair(requests=[dict(kind='permission')])
        self.call('collect', self.folder, ok=False)
        self.change(requests=[], wait_reason='unknown')
        self.call('collect', self.folder, ok=False)
        self.change(wait_reason='usage_limit', pending_command_id='unverified')
        self.call('collect', self.folder, ok=False)
        self.assertFalse(self.b.with_suffix('.json').exists())


class PaseoEvidence(unittest.TestCase):
    def setUp(self):
        self.p = p = recovery.PaseoRecovery()
        self.addCleanup(p.doCleanups)
        p.setUp()
        p.start()
        self.db = p.db
        self.db.executescript("""
            CREATE TABLE timeline_text(scope_id INTEGER,seq_start INTEGER,seq INTEGER,text_json TEXT);
            CREATE TABLE agent_message_queue_items(recipient_id TEXT);
            INSERT INTO timeline_text VALUES(2,2,2,'"another scope"'), (1,1,2,'"another row"');
        """)
        self.sent = dict(type='user_message', text='audit', messageId='input')
        self.store(1, self.sent, 'turn')
        p.logs.append(self.sent)
        self.collect = lambda *flags: p.run_dispatch('collect', p.brief_file, *flags)
        self.finish = lambda: p.run_dispatch('collect', p.single, '--finish')

    def store(self, seq, item, turn, **fields):
        row = dict(turnId=turn, seqStart=seq, seqEnd=seq, item=item)
        row.update(fields)
        self.db.execute(
            'INSERT INTO timeline_rows VALUES(1,?,?,NULL,?,?)', (seq, turn, item['type'], json.dumps(row))
        )
        self.db.commit()

    def answer(self, chunks, shown, turn='turn', failed=False):
        item = dict(type='assistant_message', text='')
        if not failed:
            item.update(messageId='answer')
        self.p.logs.append(dict(item, text=shown))
        for i, part in reversed(list(enumerate(chunks, 2))):
            self.db.execute('INSERT INTO timeline_text VALUES(1,2,?,?)', (i, json.dumps(part)))
        self.store(
            2,
            item,
            turn,
            seqEnd=len(chunks) + 1,
            sourceSeqRanges=[dict(startSeq=2, endSeq=len(chunks) + 1)],
            turnMetrics=None if failed else [dict(label='Model', value='m')],
        )

    def long(self):
        parts = ['x' * 30000] * 9 + ['REJECT-END']
        self.answer(parts, 'x' * 245660 + '…[truncated 23.8 KB]')
        return ''.join(parts)

    def test_full_reply_including_verdict(self):
        expected = self.long()
        self.collect()
        self.assertEqual(json.loads(self.p.receipt.read_text())['raw'], expected)
        self.finish()

    def test_short_reply_split_inside_unicode_character(self):
        self.answer(['ok\ud83d', '\ude00\x00…[truncated 1 KB]'], 'ok😀\x00…[truncated 1 KB]')
        self.collect()
        self.assertEqual(json.loads(self.p.receipt.read_text())['raw'], self.p.logs[-1]['text'])

    def test_missing_middle_chunk(self):
        self.long()
        self.db.execute('DELETE FROM timeline_text WHERE scope_id=1 AND seq=5')
        self.db.commit()
        with self.assertRaises(ValueError):
            self.collect()
        self.assertFalse(self.p.receipt.exists())

    def test_completion_event_cannot_certify_shortened_text(self):
        self.long()
        self.p.logs.append(dict(type='turn_completed', turnId='turn'))
        self.collect()
        self.assertTrue(json.loads(self.p.receipt.read_text())['raw'].endswith('REJECT-END'))

    def test_missing_tail_on_finish(self):
        self.long()
        self.collect()
        self.db.execute('DELETE FROM timeline_text WHERE seq=11')
        self.db.commit()
        with self.assertRaises(ValueError):
            self.finish()

    def test_changed_tail_on_continue(self):
        self.long()
        self.collect()
        self.db.execute('UPDATE timeline_text SET text_json=? WHERE seq=11', (json.dumps('ACCEPT-END'),))
        self.db.commit()
        with self.assertRaises(ValueError):
            self.p.run_dispatch('assign', self.p.brief('fix', self.p.single), '--continue', 'audit')

    def failure(self, turn='turn'):
        msg = '[System Error] quota exhausted'
        self.answer([msg], msg, turn, failed=True)
        self.p.snap.update(
            status='error',
            lastError='quota exhausted',
            attentionReason='error',
            pendingPermissions=[],
            waitingOn=None,
            backgroundWork=None,
            nextTurnPending=None,
        )

    def retry(self):
        self.p.run_dispatch('assign', self.p.brief('retry', self.p.single), '--at', self.p.main, '--to', 'p')

    def test_verified_failure_allows_fresh_assignment_only(self):
        self.failure()
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.collect()
        self.assertFalse(self.p.receipt.exists())
        with self.assertRaises(ValueError):
            self.p.run_dispatch('assign', self.p.brief('fix', self.p.single), '--continue', 'audit')
        self.retry()
        self.assertEqual(self.p.creates, 2)

    def test_unlinked_system_error_needs_named_confirmation(self):
        self.failure(None)
        with self.assertRaisesRegex(ValueError, 'confirm-stopped'):
            self.collect()
        with self.assertRaises(ValueError):
            self.retry()
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.collect('--confirm-stopped')
        self.assertFalse(self.p.receipt.exists())
        self.finish()

    def test_failure_proof_checked_at_finish(self):
        self.failure()
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.collect()
        self.p.snap.update(lastError='different')
        with self.assertRaises(ValueError):
            self.finish()
        self.p.snap.update(lastError='quota exhausted')
        self.finish()

    def test_resumed_failure_blocks_reassignment_and_finish(self):
        self.failure()
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.collect()
        self.p.snap.update(backgroundWork={'count': 1})
        with self.assertRaises(ValueError):
            self.retry()
        with self.assertRaises(ValueError):
            self.finish()

    def test_failed_status_is_not_proof(self):
        self.p.snap.update(status='error', lastError='quota exhausted', pendingPermissions=[])
        with self.assertRaises(ValueError):
            self.collect()
        with self.assertRaises(ValueError):
            self.retry()

    def test_failure_from_different_turn(self):
        self.failure('another')
        with self.assertRaises(ValueError):
            self.collect('--confirm-stopped')
        with self.assertRaises(ValueError):
            self.retry()

    def test_failure_with_pending_activity(self):
        self.failure(None)
        for field, value in [
            ('activeTurn', {'turnId': 'turn'}),
            ('backgroundWork', {'count': 1}),
            ('nextTurnPending', True),
            ('waitingOn', ['task']),
            ('pendingPermissions', [{'id': 'req'}]),
            ('lastError', 'other'),
        ]:
            with self.subTest(field=field):
                old = self.p.snap[field]
                self.p.snap[field] = value
                with self.assertRaises(ValueError):
                    self.collect('--confirm-stopped')
                self.p.snap[field] = old
                with self.assertRaises(ValueError):
                    self.retry()
        self.db.execute('INSERT INTO agent_message_queue_items VALUES ("agent")')
        self.db.commit()
        with self.assertRaises(ValueError):
            self.collect('--confirm-stopped')
        with self.assertRaises(ValueError):
            self.retry()


if __name__ == '__main__':
    unittest.main()
