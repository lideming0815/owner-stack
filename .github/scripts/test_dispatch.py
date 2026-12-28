import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[2] / 'skills'


class DispatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / 'candidate A'
        self.work.mkdir()
        (self.work / 'untracked').write_text('pending')
        self.brief = self.root / 'review.md'
        self.brief.write_text('Read worker.md first.\nReview candidate A.')
        self.env = dict(PATH=f'{self.root}:{os.environ["PATH"]}', HOME=str(self.root),
                        session='session:project', parent='block:parent', ticket_dir=str(self.work),
                        worker='reader', title='A review 2', brief=str(self.brief), ticket='A',
                        server='host', project='main', workspace='review', provider='pi', model='m',
                        projects='[{"projectId":"main","name":"demo"}]', mode='plan', thinking='high')
        for tool in ('rex-pack', 'paseo'):
            path = self.root / tool
            path.write_text('''#!/bin/sh
case "$1 $2" in
  'daemon status') echo '{"serverId":"host","connectedDaemon":"reachable"}';;
  'project ls') echo "${projects:-[]} ";;
  'workspace ls')
    if [ "$background" = yes ] && [ "$3" != --background ]; then echo '[]'; exit 0; fi
    printf '[{"workspaceId":"review","project":"demo","cwd":"%s"}]' "$HOME/candidate A";;
  'cleanup '*) touch "$HOME/rex-cleanup"; exit 1;;
  'permit ls') echo '[]';;
  'ls '*) printf '[{"id":"agent","workspaceId":"%s","status":"idle","waitingOn":0}]' "${actual:-review}";;
  'launch '*|'run '*)
    printf '%s\\n' "$1" >> "$HOME/starts"
    printf '%s\\0' "$@" > "$HOME/args"
    [ -z "$timeout" ] || exit 124
    printf '{"id":"job","worker_session":"session:project","worker_parent":"%s","workdir":"%s","command_id":"c1","agentId":"agent","cwd":"%s"}' "${actual:-block:parent}" "$HOME/candidate A" "$HOME/candidate A";;
  *) exit 2;;
esac
''')
            path.chmod(0o755)

    def recipe(self, mode, platform):
        installed = self.root / mode
        if not installed.exists():
            for skill in (mode, 'setup-owner-stack'):
                shutil.copytree(SKILLS / skill, installed / skill)
        entry = 'delegation' if mode == 'poteto-mode' else platform
        page = installed / mode / 'references' / (entry + '.md')
        target = f'../../setup-owner-stack/references/{platform}.md'
        self.assertIn(target, page.read_text())
        code, = re.findall(r'```sh\n(.*?)\n```', (page.parent / target).read_text(), re.S)
        return code

    def dispatch(self, code, ok, **overrides):
        starts = self.root / 'starts'
        starts.unlink(missing_ok=True)
        result = subprocess.run(['sh', '-c', code], cwd=self.root, env=dict(self.env, **overrides),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        if not starts.exists():
            return []
        self.assertEqual(len(starts.read_text().splitlines()), 1)
        return (self.root / 'args').read_bytes().decode().split('\0')[:-1]

    def test_installed_dispatch(self):
        for mode in ('owner-mode', 'poteto-mode'):
            for platform in ('rex-pack', 'paseo'):
                with self.subTest(mode=mode, platform=platform):
                    code = self.recipe(mode, platform)
                    if platform == 'rex-pack':
                        flags = {'--session': 'session:project', '--block': 'block:parent',
                                 '-w': 'reader', '-d': str(self.work), '-f': str(self.brief), '--label': 'A review 2'}
                        invalid = [dict(parent=''), dict(session=''), dict(session='project'), dict(parent='shell')]
                    else:
                        flags = {'--workspace': 'review', '--title': 'A review 2', '--label': 'ticket=A',
                                 '--provider': 'pi', '--model': 'm', '--mode': 'plan', '--thinking': 'high'}
                        invalid = [dict(server='wrong'), dict(workspace='other'), dict(project=''),
                                   dict(project='other'), dict(projects='[]'), dict(background='yes'),
                                   dict(projects='[{"projectId":"main","name":"demo"},{"projectId":"other","name":"demo"}]')]
                    args = self.dispatch(code, True)
                    for flag, value in flags.items():
                        self.assertEqual(args[args.index(flag) + 1], value)
                    self.assertFalse({'--new-session', '--tab', '--worktree', '--trust', '--approvals',
                                      '--new-workspace', '--cwd'} & set(args))
                    if platform == 'paseo':
                        self.assertEqual(args[-1], self.brief.read_text())
                    else:
                        alias = self.root / mode / 'alias'
                        alias.symlink_to(self.work, target_is_directory=True)
                        self.assertEqual(self.dispatch(code, True, ticket_dir=str(alias) + '/'), args)
                        alias.unlink()
                    for case in [*invalid, dict(title=''), dict(ticket_dir='.'), dict(brief='missing'),
                                 dict(brief=str(self.work))]:
                        self.assertEqual(self.dispatch(code, False, **case), [], case)
                    for case in (dict(timeout='yes'), dict(actual='other')):
                        self.assertTrue(self.dispatch(code, False, **case))

    def test_paseo_target_and_round(self):
        tools = SKILLS / 'owner-mode/scripts'

        def call(script, *args, ok=True):
            result = subprocess.run([sys.executable, tools / script, *args], env=self.env,
                                    cwd=self.work, text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
            return result.stdout

        wait = ('wait_agents.py', '--once', '--target', 'host', 'review', 'agent')
        self.assertIn('IDLE agent', call(*wait))
        call(*wait[:3], 'other', 'review', 'agent', ok=False)
        call(*wait[:4], 'other', 'agent', ok=False)
        for args in (['init', '-q'], ['-c', 'user.email=test@example.com', '-c', 'user.name=test',
                                    'commit', '-qm', 'base', '--allow-empty']):
            subprocess.run(['git', *args], cwd=self.work, env=self.env, check=True)
        call('batch.py', 'start', 'one', '--platform', 'paseo')
        record = ('batch.py', 'record', 'one', '--source', self.brief, '--task', 'agent',
                  '--paseo-round', 'host', 'main', 'review')
        call(*record, 'input1', '--name', 'first')
        call(*record, 'input1', '--name', 'duplicate', ok=False)
        call(*record, 'input2', '--name', 'second')
        folder = self.work / '.owner-mode/one'
        self.assertFalse((folder / 'duplicate.json').exists())
        self.assertFalse((self.root / 'rex-cleanup').exists())
        saved = json.loads((folder / 'first.json').read_text())
        self.assertEqual([saved[k] for k in ('serverId', 'projectId', 'workspaceId', 'task', 'round', 'raw')],
                         ['host', 'main', 'review', 'agent', 'input1', self.brief.read_text()])


if __name__ == '__main__':
    unittest.main()
