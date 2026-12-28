import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

SKILLS = Path(__file__).resolve().parents[2] / 'skills'


class HandoffTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = dict(HOME=str(self.root), PATH=f'{self.root}:{os.environ["PATH"]}')
        self.batch = [sys.executable, self.root / 'owner-mode/scripts/batch.py']
        self.call('git', 'init', '-q')
        self.call('git', '-c', 'user.email=test@example.com', '-c', 'user.name=test',
                  'commit', '-qm', 'base', '--allow-empty')
        shutil.copytree(SKILLS / 'setup-owner-stack', self.root / 'setup-owner-stack')

    def call(self, *args):
        return subprocess.check_output(args, cwd=self.root, env=self.env, text=True, timeout=10,
                                       stderr=subprocess.STDOUT)

    def install(self, mode, platform):
        shutil.copytree(SKILLS / mode, self.root / mode)
        page = 'delegation' if mode == 'poteto-mode' else platform
        entry = self.root / mode / 'references' / (page + '.md')
        target = f'../../setup-owner-stack/references/{platform}.md'
        self.assertIn(target, entry.read_text())
        return entry.read_text(), (entry.parent / target).read_text()

    def test_rex_handoff_before_first_receipt(self):
        owner, shared = self.install('owner-mode', 'rex-pack')
        self.call(*self.batch, 'start', 'one', '--platform', 'rex')
        self.call(*self.batch, 'start', 'two', '--platform', 'rex')
        directory = self.root / '.owner-mode/one'
        brief = directory / 'review.md'
        brief.write_text('Review the pending changes')
        other = directory.parent / 'two/review.md'
        other.write_text('Other batch')
        stub = self.root / 'rex-pack'
        stub.write_text('''#!/bin/sh
case "$1" in
  launch)
    while [ "$#" -gt 0 ]; do
      if [ "$1" = -f ]; then printf %s "$2" > "$HOME/issued"; fi
      shift
    done
    echo "$JOB";;
  ls) echo "$JOBS";;
  log) echo "$LOG";;
  *) exit 2;;
esac
''')
        stub.chmod(0o755)
        job = dict(id='ours', status='running', worker_session='session:s', worker_parent='block:b',
                   command_id='c1', workdir=str(self.root))
        self.env.update(session='session:s', parent='block:b', title='review 1', ticket_dir=str(self.root),
                        worker='reader', batch_dir=str(directory), JOB=json.dumps(job),
                        JOBS=json.dumps([job, dict(job, id='unbound'), dict(job, id='theirs')]))
        guard, = re.findall(r'```sh\n(.*?)\n```', owner, re.S)
        launch, = re.findall(r'```sh\n(.*?)\n```', shared, re.S)
        issued = self.root / 'issued'
        alias = directory / 'alias.md'
        alias.symlink_to(other)
        for bad in (other, alias):
            self.env['brief'] = str(bad)
            with self.assertRaises(subprocess.CalledProcessError):
                self.call('sh', '-ec', guard + '\n' + launch)
            self.assertFalse(issued.exists())
        self.env['brief'] = str(brief)
        self.call('sh', '-ec', guard + '\n' + launch)
        path = issued.read_text() if issued.exists() else None
        launches = [('ours', path), ('unbound', None), ('theirs', str(other))]
        self.env['LOG'] = json.dumps([dict(op='job.launch', job_id=key, detail=dict(brief=source))
                                      for key, source in launches])
        shown = self.call(*self.batch, 'show', 'one')
        self.assertIn('ours running', shown)
        self.assertNotIn('theirs', shown)
        self.assertNotIn('unbound', shown)
        self.assertFalse(list(directory.glob('*.json')))

    def test_concurrent_receipts(self):
        self.install('owner-mode', 'paseo')
        self.call(*self.batch, 'start', 'one', '--platform', 'paseo')
        cmd = [*self.batch, 'record', 'one', '--task', 'agent', '--paseo-round', 'server', 'project', 'ws']
        fifo = self.root / 'pending'
        os.mkfifo(fifo)
        (self.root / 'report').write_text('final')
        with subprocess.Popen([*cmd, 'input1', '--name', 'first', '--source', fifo], env=self.env,
                              cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
            try:
                deadline = time.monotonic() + 5
                while True:
                    try:
                        writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                        break
                    except OSError:
                        if first.poll() is not None or time.monotonic() > deadline:
                            raise
                        time.sleep(0.01)
                with os.fdopen(writer, 'w') as output:
                    self.call(*cmd, 'input1', '--name', 'second', '--source', 'report')
                    output.write('final')
                _, error = first.communicate(timeout=5)
                self.assertNotEqual(first.returncode, 0)
                self.assertIn(b'second.json', error)
            finally:
                if first.poll() is None:
                    first.kill()
        self.call(*cmd, 'input2', '--name', 'third', '--source', 'report')
        files = (self.root / '.owner-mode/one').glob('*.json')
        self.assertCountEqual([json.loads(p.read_text())['round'] for p in files], ['input1', 'input2'])

    def test_paseo_mcp(self):
        target = dict(serverId='srv', projectId='project', workspaceId='ws', cwd='/work/candidate')
        profile = dict(provider='codex', model='gpt-5.4', modeId='read-only', thinkingOptionId='high',
                       options={'fast_mode': False}, systemPrompt='Report only', notes='reviewer')
        data = dict(target=target, profileHost='srv', profile=profile, inspection=target,
                    title='A review 1', ticket='A', brief='Review this candidate')
        reply = dict(serverId='srv', workspaceId='ws', cwd='/work/candidate', agentId='agent',
                     type='codex', currentModeId='read-only', status='running')

        def apply(rule, row):
            result = subprocess.run(['jq', '-c', rule], input=json.dumps(row), text=True,
                                    capture_output=True, check=True, timeout=5)
            return [json.loads(line) for line in result.stdout.splitlines()]

        for mode in ('owner-mode', 'poteto-mode'):
            with self.subTest(mode=mode):
                _, page = self.install(mode, 'paseo')
                prepare, reconcile = re.findall(r'```jq\n(.*?)\n```', page, re.S)
                request, = apply(prepare, data)
                self.assertEqual(request, dict(name='create_agent', arguments=dict(
                    serverId='srv', workspaceId='ws', title='A review 1', initialPrompt='Review this candidate',
                    provider='codex/gpt-5.4', labels={'ticket': 'A'}, settings=dict(modeId='read-only',
                    thinkingOptionId='high', features={'fast_mode': False}, systemPrompt='Report only'))))
                minimal = dict(provider='codex', model='gpt-5.4')
                plain, = apply(prepare, dict(data, profile=minimal))
                self.assertEqual(plain['arguments']['settings'], {})
                for key in target:
                    self.assertEqual(apply(prepare, dict(data, inspection={**target, key: 'other'})), [])
                for bad in (dict(profileHost='other'), dict(profile=None), dict(profile=dict(profile, model=None))):
                    self.assertEqual(apply(prepare, dict(data, **bad)), [])
                self.assertEqual(apply(reconcile, dict(request=request, reply=reply, target=target)), ['agent'])
                mismatches = [{**reply, k: 'other'} for k in ('serverId', 'workspaceId', 'cwd', 'type', 'currentModeId')]
                for bad in [None, {}, dict(reply, agentId=''), *mismatches]:
                    self.assertEqual(apply(reconcile, dict(request=request, reply=bad, target=target)), [dict(
                        name='list_agents', arguments=dict(serverId='srv', workspaceId='ws',
                                                         labels={'ticket': 'A'}, includeBackground=True))])


if __name__ == '__main__':
    unittest.main()
