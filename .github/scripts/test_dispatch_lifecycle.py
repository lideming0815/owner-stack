"""Exercise the same handoff after success, failure, autonomous work and idle cleanup."""

import json
import unittest
from unittest.mock import patch

import test_dispatch_evidence as evidence


class PaseoLifecycle(unittest.TestCase):
    def setUp(self):
        self.case = evidence.PaseoEvidence()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.p = self.case.p
        self.p.snap['pendingPermissions'] = []
        self.collect = self.case.collect
        self.finish = self.case.finish

    def close(self):
        # Paseo 0.21.6 buildStoredAgentPayload omits activeTurn but retains lastError.
        self.p.snap.update(status='closed')
        self.p.snap.pop('activeTurn', None)

    def success(self):
        self.case.answer(['OK'], 'OK')

    def other(self):
        folder = self.p.home / 'other'
        folder.mkdir(exist_ok=True)
        with patch.object(self.p, 'single', folder):
            self.p.run_dispatch(
                'assign',
                self.p.brief('other', folder),
                '--platform',
                'paseo',
                '--at',
                self.p.main,
                '--to',
                'p',
            )
        records = self.p.home / '.local/state/owner-stack/dispatch'
        scopes = {json.loads(path.read_text())['scope'] for path in records.glob('*.json')}
        self.assertEqual(scopes, {str(folder), str(self.p.single)})

    def reject_assignment(self, launch):
        with self.assertRaises(ValueError):
            launch()
        self.assertEqual(self.p.creates, 1)

    def test_reactivated_success_blocks_same_record(self):
        self.success()
        self.collect()
        self.p.snap.update(status='running', activeTurn={'turnId': 'autonomous'})
        self.reject_assignment(self.case.retry)
        self.p.snap.update(status='idle', activeTurn=None)
        self.case.retry()
        self.assertEqual(self.p.creates, 2)

    def test_reactivated_success_blocks_other_record_and_is_visible(self):
        self.success()
        self.collect()
        self.p.snap.update(status='running')
        self.reject_assignment(self.other)
        self.assertIn('待核实', self.p.run_dispatch('show', self.p.single))
        self.p.snap.update(status='idle')
        self.other()
        self.assertEqual(self.p.creates, 2)

    def test_reactivated_paseo_blocks_rex_in_another_record(self):
        self.success()
        self.collect()
        self.p.snap.update(status='running')
        folder = self.p.home / 'rex-record'
        folder.mkdir()
        with patch.object(self.p, 'single', folder):

            def launch():
                self.p.run_dispatch(
                    'assign', self.p.brief('writer', folder), '--at', self.p.main, '--to', 'reader'
                )

            self.reject_assignment(launch)
            ledger = self.p.home / 'ledger'
            self.assertFalse(ledger.read_text())
            self.p.snap.update(status='idle')
            launch()
            self.assertEqual(len(ledger.read_text().splitlines()), 1)

    def test_only_latest_round_is_rechecked_after_followup(self):
        self.success()
        self.collect()
        fix = self.p.brief('fix', self.p.single)
        self.p.run_dispatch('assign', fix, '--continue', 'audit')
        self.p.project(turn='next')
        self.p.run_dispatch('collect', fix)
        self.p.snap.update(status='running')
        self.reject_assignment(self.other)
        self.close()
        self.other()
        self.assertEqual(self.p.creates, 2)

    def test_activity_or_identity_change_blocks_new_writer(self):
        self.success()
        self.collect()

        for update in (
            {'status': 'unknown'},
            {'activeTurn': {'turnId': 'new'}},
            {'backgroundWork': {'count': 1}},
            {'nextTurnPending': True},
            {'waitingOn': ['other']},
            {'pendingPermissions': [{'id': 'r'}]},
            {'workspaceId': 'another'},
            {'labels': {'dispatch': 'foreign'}},
        ):
            with self.subTest(update=update), patch.dict(self.p.snap, update):
                self.reject_assignment(self.other)
        self.other()

    def queue(self):
        self.p.db.execute('INSERT INTO agent_message_queue_items VALUES ("agent")')
        self.p.db.commit()

    def test_success_does_not_release_a_queued_writer(self):
        self.success()
        self.collect()
        self.queue()
        self.reject_assignment(self.other)
        with self.assertRaises(ValueError):
            self.p.run_dispatch('assign', self.p.brief('fix', self.p.single), '--continue', 'audit')
        with self.assertRaises(ValueError):
            self.finish()

    def test_no_queue_evidence_blocks_release(self):
        self.success()
        self.collect()
        self.p.db.execute('DROP TABLE agent_message_queue_items')
        self.p.db.commit()
        self.reject_assignment(self.other)
        self.p.db.execute('CREATE TABLE agent_message_queue_items(recipient_id TEXT)')
        self.p.db.commit()
        self.other()

    def test_closed_before_first_collection(self):
        expected = self.case.long()
        self.close()
        self.collect()
        self.assertEqual(json.loads(self.p.receipt.read_text())['raw'], expected)
        self.finish()
        self.finish()

    def test_closed_can_release_then_block_again_on_wake(self):
        self.success()
        self.collect()
        self.close()
        self.assertIn('已收件', self.p.run_dispatch('show', self.p.single))
        self.p.snap.update(status='running', activeTurn={'turnId': 'new'})
        self.reject_assignment(self.other)
        self.p.snap.update(status='idle', activeTurn=None)
        self.other()

    def test_closed_after_collection(self):
        self.success()
        self.collect()
        self.close()
        self.finish()

    def test_closed_after_collection_still_requires_full_text(self):
        self.success()
        self.collect()
        self.close()
        self.p.db.execute('DELETE FROM timeline_text')
        self.p.db.commit()
        self.reject_assignment(self.other)
        with self.assertRaises(ValueError):
            self.finish()

    def test_closed_with_pending_work_cannot_be_released(self):
        self.success()
        self.collect()
        self.close()
        self.p.snap.update(backgroundWork={'count': 1})
        self.reject_assignment(self.other)
        self.p.snap.pop('backgroundWork')
        self.queue()
        self.reject_assignment(self.other)
        with self.assertRaises(ValueError):
            self.finish()

    def test_closed_missing_permissions_cannot_release(self):
        self.success()
        self.collect()
        self.close()
        del self.p.snap['pendingPermissions']
        self.reject_assignment(self.other)

    def test_closed_cannot_replace_missing_success_evidence(self):
        self.success()
        self.p.logs.append({'type': 'turn_completed', 'turnId': 'turn'})
        self.collect()
        self.close()
        self.p.db.execute('UPDATE timeline_rows SET retired_by=3 WHERE seq_start=2')
        self.p.db.commit()
        with self.assertRaises(ValueError):
            self.finish()
        self.reject_assignment(self.other)
        self.p.db.execute('UPDATE timeline_rows SET retired_by=NULL WHERE seq_start=2')
        self.p.db.commit()
        self.finish()

    def confirm(self):
        with self.assertRaisesRegex(ValueError, '已记录停写'):
            self.collect('--confirm-stopped')
        self.assertFalse(self.p.receipt.exists())

    def test_closed_after_confirmed_failure_can_finish(self):
        self.case.failure(None)
        self.confirm()
        self.close()
        self.finish()

    def test_closed_after_confirmed_failure_can_reassign(self):
        self.case.failure(None)
        self.confirm()
        self.close()
        self.other()
        self.assertEqual(self.p.creates, 2)

    def test_closed_before_failure_confirmation(self):
        self.case.failure(None)
        self.close()
        with self.assertRaisesRegex(ValueError, 'confirm-stopped'):
            self.collect()
        self.reject_assignment(self.other)
        self.confirm()
        self.finish()

    def test_closed_changed_failure_cannot_release(self):
        self.case.failure(None)
        self.confirm()
        self.close()
        self.p.snap.update(lastError='other')
        self.reject_assignment(self.other)
        with self.assertRaises(ValueError):
            self.finish()
        self.p.snap.update(lastError='quota exhausted')
        self.queue()
        self.reject_assignment(self.other)
        with self.assertRaises(ValueError):
            self.finish()
        self.p.db.execute('DELETE FROM agent_message_queue_items')
        self.p.db.commit()
        self.finish()

    def multiline(self, suffix):
        error = 'quota exceeded\n\nretry later'
        message = '[System Error] ' + error + suffix
        self.case.answer([message], message, None, failed=True)
        self.p.snap.update(status='error', lastError=error, attentionReason='error')

    def test_multiline_error(self):
        self.multiline('')
        self.confirm()
        self.finish()

    def test_multiline_error_with_diagnostic(self):
        self.multiline('\n\ncode: 429\n\nprovider note')
        self.confirm()
        self.close()
        self.finish()

    def test_error_prefix_is_not_a_match(self):
        self.multiline(' than expected')
        with self.assertRaises(ValueError):
            self.collect('--confirm-stopped')
        self.reject_assignment(self.other)
        self.p.snap.update(lastError='quota exceeded\n\nretry later than expected')
        self.confirm()


if __name__ == '__main__':
    unittest.main()
