"""A failed receipt write must not close a worker or leave a partial public receipt."""

import json
import unittest
from unittest.mock import patch

from test_dispatch_recovery import Sandbox


class Receipt(Sandbox):
    def launch(self, owner):
        self.call('start', 'upgrade', '--repo', self.hub)
        self.cli = self.batch if owner else self.dispatch
        self.a = self.brief('a', self.folder if owner else self.single)
        self.target = self.a.with_suffix('.json')
        self.call('assign', self.a, '--at', self.tree, '--to', 'reader', cli=self.cli)
        self.folded = self.home / 'folded'
        stub = self.home / 'rex-pack'
        stub.write_text(stub.read_text().replace(
            "    if op=='cleanup':",
            "    if op=='cleanup':\n        (home/'folded').touch()",
        ))

    def conflict(self, owner):
        self.launch(owner)
        self.target.write_text('{"other":1}')
        self.call('collect', self.a, cli=self.cli, ok=False)
        self.assertEqual(self.target.read_text(), '{"other":1}')
        self.assertFalse(self.folded.exists())
        self.target.unlink()
        self.call('collect', self.a, cli=self.cli)
        self.assertTrue(self.folded.exists())
        self.assertEqual(json.loads(self.target.read_text())['raw'], 'raw report\n')

    def test_owner_conflict(self):
        self.conflict(True)

    def test_standalone_conflict(self):
        self.conflict(False)

    def test_owner_already_has_round(self):
        self.launch(True)
        event = json.loads((self.home / 'ledger').read_text())
        other = {'task': event['job_id'], 'round': event['detail']['command_id'], 'platform': 'rex',
                 'cwd': str(self.tree), 'branch': '', 'head': '', 'raw': 'already saved'}
        (self.folder / 'earlier.json').write_text(json.dumps(other))
        self.assertIn('earlier.json', self.call('collect', self.a, cli=self.cli, ok=False))
        self.assertFalse(self.target.exists())
        self.assertFalse(self.folded.exists())

    def test_interrupted_serialization_can_retry(self):
        self.launch(False)
        dump = json.dump

        def interrupt(obj, output, **kwargs):
            if 'raw' in obj:
                output.write('{')
                raise KeyboardInterrupt
            return dump(obj, output, **kwargs)

        with patch.object(json, 'dump', interrupt), self.assertRaises(KeyboardInterrupt):
            self.run_dispatch('collect', self.a)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.folded.exists())
        self.run_dispatch('collect', self.a)
        self.assertTrue(self.folded.exists())
        self.assertEqual(json.loads(self.target.read_text())['raw'], 'raw report\n')


class RetainedHost(Sandbox):
    def handoff(self, cross_record):
        self.call('start', 'upgrade', '--repo', self.hub)
        first = self.brief('first')
        self.call('assign', first, '--at', self.tree, '--to', 'reader')
        job = next(self.home.glob('job-*'))
        idle = {**json.loads(job.read_text()), 'transport': 'host'}
        job.write_text(json.dumps(idle))
        self.call('collect', first)
        self.assertIn(idle['block_id'], json.loads((self.home / 'blocks').read_text()))
        job.write_text(json.dumps({**idle, 'status': 'running', 'command_id': 'external'}))
        other = self.brief('second', self.single if cross_record else self.folder)
        cli = self.dispatch if cross_record else self.batch
        args = ('assign', other, '--at', self.tree, '--to', 'reader')
        self.call(*args, cli=cli, ok=False)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)
        job.write_text(json.dumps(idle))
        self.call(*args, cli=cli)
        events = (self.home / 'ledger').read_text().splitlines()
        self.assertEqual(len(events), 2)
        self.assertNotEqual(json.loads(events[-1])['path'], str(self.tree))

    def test_same_record(self):
        self.handoff(False)

    def test_cross_record(self):
        self.handoff(True)


if __name__ == '__main__':
    unittest.main()
