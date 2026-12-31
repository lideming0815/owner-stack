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


if __name__ == '__main__':
    unittest.main()
