"""Exercise the public commands in an isolated install, without model accounts."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[2] / 'skills'
CLI = r"""
import json, os, sys, uuid
from pathlib import Path
home = Path.home()
args = sys.argv[1:]
def arg(k): return args[args.index(k) + 1]
def emit(obj, code=0):
    print(json.dumps(obj))
    sys.exit(code)
def read(f): return json.loads((home / f).read_text())
def save(f, data): (home / f).write_text(json.dumps(data))
def jobs(): return [read(f) for f in home.glob('job-*')]
def blocks():
    return [dict(block_id=k, window_id='window:w') for k in read('blocks')]
if Path(sys.argv[0]).name == 'rex':
    assert args.pop(0) == '--autostart=false'
    if args[0]=='whoami': emit(dict(instance_id=os.getenv('INSTANCE','local'), host_id='here'))
    if args[:2]==['api','call'] and 'session.create' in args:
        data=json.loads(sys.stdin.read() if args[-1]=='-' else args[-1])
        assert data['idempotency_key'] and data['initial_windows'][0]['layout']['block']['options']['exit']['on_completion'] is False
        with (home/'creates').open('a') as f: print('create',file=f)
        save('blocks',['block:p'])
        emit(dict(session_id='session:s',initial_windows=[dict(window_id='window:w',block_ids=['block:p'])]))
    if args[:2]==['session','ls']:
        emit(dict(sessions=[dict(session_id='session:s')] if (home/'blocks').exists() else []))
    if args[:2]==['block','inspect']:
        b=args[2]
        if b not in read('blocks'): sys.exit(1)
        emit(dict(session_id='session:s',block=dict(window_id='window:w',block_id=b)))
    if args[:2]==['block','call']: emit(dict(last_exit=dict(exit_code=0)))
    if args[0]=='client': emit(dict(clients=[]))
    if 'session.list_blocks' in args: emit(dict(blocks=blocks()))
    if args[:2]==['window','ls']: emit(dict(windows=[{}] if blocks() else []))
    if args[:2]==['block','close']:
        assert read('blocks')==['block:p'] and args[-1]=='block:p'
        save('blocks',[]);sys.exit(0)
    if args[0]=='kill':
        assert args[1]=='session:s' and not blocks()
        (home/'blocks').unlink();sys.exit(0)
else:
    op=args[0]
    if op=='workers': emit([dict(id='reader',name='test',notes='review',provider='codex',model='a',installed=True)])
    if op=='ls': sys.exit('REX_BLOCK is not set')
    if op=='log': emit([json.loads(line) for line in (home/'ledger').read_text().splitlines()])
    if op in ('launch','send'):
        if op=='launch':
            assert arg('--session')=='session:s' and arg('--block')=='block:p'
            assert arg('-w')=='reader' and '--trust' not in args
            j='job-'+uuid.uuid4().hex
            b='block:'+j
            row=dict(id=j,worker_parent='block:p',worker_session='session:s',workdir=arg('-d'),turn=1,block_id=b)
            save('blocks',[*read('blocks'),b])
        else:
            j=args[1];row=read(j);row['turn']+=1
            assert args[2]=='rework text'
        c=uuid.uuid4().hex
        row.update(command_id=c,status='done',pending_command_id=None)
        save(j,row)
        event=dict(op='job.'+op,outcome='ok',job_id=j,owner_pane='block:p',path=row['workdir'],
                   detail=dict(worker='reader',command_id=c,brief=arg('-f') if op=='launch' else None))
        with (home/'ledger').open('a') as f:print(json.dumps(event),file=f)
        if os.getenv('LOST'): sys.exit(124)
        emit(row)
    if op=='status': emit(dict(job=read(args[1])))
    if op=='result': print('raw report');sys.exit(0)
    if op=='cleanup':
        assert '--done' in args
        j=args[1];row=read(j)
        if '--if-reopenable' in args: emit([dict(id=j,pane='none',reason='cannot reopen codex workers')])
        save('blocks',[b for b in read('blocks') if b!=row['block_id']])
        row['block_id']=None;save(j,row)
        emit([dict(id=j,pane='closed',worktree='none',reason=None)])
sys.exit('unexpected '+str(args))
"""


class Managed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.env = dict(
            HOME=str(self.home),
            PATH=f'{self.home}:{os.environ["PATH"]}',
            PYTHONDONTWRITEBYTECODE='1',
            GIT_CONFIG_NOSYSTEM='1',
            GIT_CONFIG_GLOBAL=str(self.home / '.gitconfig'),
        )
        for tool in ('rex', 'rex-pack'):
            file = self.home / tool
            file.write_text('#!' + sys.executable + '\n' + CLI)
            file.chmod(0o700)
        for skill in ('owner-mode', 'setup-owner-stack'):
            shutil.copytree(SKILLS / skill, self.home / skill)
        self.batch = self.home / 'owner-mode/scripts/batch.py'
        self.dispatch = self.home / 'setup-owner-stack/scripts/dispatch.py'
        self.main = self.home / 'desk'
        self.hub = self.home / 'hub'
        self.tree = self.home / 'hub work'
        self.folder = self.main / '.owner-mode/upgrade'
        self.single = self.home / 'review'
        self.single.mkdir()
        (self.home / 'ledger').touch()
        for repo in (self.main, self.hub):
            subprocess.run(['git', 'init', '-q', repo], env=self.env, check=True)
            subprocess.run(
                [
                    'git',
                    '-C',
                    repo,
                    '-c',
                    'user.name=t',
                    '-c',
                    'user.email=t@localhost',
                    'commit',
                    '--allow-empty',
                    '-qm',
                    'base',
                ],
                env=self.env,
                check=True,
            )
        self.git('worktree', 'add', '-q', '--detach', self.tree)
        self.git('config', '--global', 'ownerStack.platform', 'rex')

    def git(self, *args):
        return subprocess.check_output(['git', '-C', self.hub, *args], env=self.env, text=True).strip()

    def call(self, *args, ok=True, cli=None, **env):
        p = subprocess.run(
            [sys.executable, cli or self.batch, *args],
            cwd=self.main,
            env=dict(self.env, **env),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(p.returncode == 0, ok, (args, p.stdout, p.stderr))
        return p.stdout + p.stderr

    def brief(self, name, folder=None):
        f = (folder or self.folder) / (name + '.md')
        f.write_text('rework text' if name == 'fix' else 'do ' + name)
        return f

    def test_cross_repo_and_rework(self):
        self.call('start', 'upgrade', '--repo', self.hub)
        a, b = self.brief('hub'), self.brief('desktop')
        self.assertIn('reader', self.call('people', self.folder))
        self.assertFalse((self.home / 'creates').exists())
        self.call('assign', a, '--at', self.tree, '--to', 'reader')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.assertIn('hub', self.call('show', 'upgrade'))
        self.call('collect', self.folder, '--finish', ok=False)
        for brief in (a, b, a):
            self.call('collect', brief)
        first = json.loads((self.folder / 'hub.json').read_text())
        self.assertEqual((first['cwd'], first['raw']), (str(self.tree), 'raw report\n'))
        fix = self.brief('fix')
        self.call('assign', fix, '--continue', 'hub')
        self.call('collect', fix)
        next_round = json.loads((self.folder / 'fix.json').read_text())
        self.assertEqual(first['task'], next_round['task'])
        self.assertNotEqual(first['round'], next_round['round'])
        self.assertEqual((self.home / 'creates').read_text().count('create'), 1)
        self.call('collect', self.folder, '--finish')
        self.call('collect', self.folder, '--finish')
        self.assertFalse((self.home / 'blocks').exists())
        self.assertTrue(self.tree.exists())

    def test_external_lost_reply_and_overlapping_assign(self):
        self.call('start', 'upgrade')
        b = self.brief('job')
        cmd = ('assign', b, '--at', self.main, '--to', 'reader')
        self.call(*cmd, LOST='1', ok=False)
        self.assertIn('job', self.call('show', 'upgrade'))
        self.call('assign', self.brief('other'), '--at', self.main, '--to', 'reader', ok=False)
        self.call('collect', b)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_poteto_concurrent_and_keep_unknown(self):
        self.call('people', self.single, cli=self.dispatch)
        b = self.brief('audit', self.single)
        cmd = [sys.executable, self.dispatch, 'assign', b, '--at', self.main, '--to', 'reader']
        ps = [
            subprocess.Popen(cmd, cwd=self.main, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for _ in range(2)
        ]
        out = [p.communicate(timeout=15) for p in ps]
        self.assertTrue(any(p.returncode == 0 for p in ps), out)
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)
        self.assertEqual((self.home / 'creates').read_text().splitlines(), ['create'])
        self.call('collect', b, cli=self.dispatch)
        blocks = self.home / 'blocks'
        orig = json.loads(blocks.read_text())
        blocks.write_text(json.dumps(orig + ['block:extra']))
        self.call('collect', self.single, '--finish', cli=self.dispatch, ok=False)
        self.assertEqual(json.loads(blocks.read_text()), orig + ['block:extra'])
        blocks.write_text(json.dumps(orig))
        self.call('collect', self.single, '--finish', cli=self.dispatch, ok=False, INSTANCE='other')
        self.assertEqual(json.loads(blocks.read_text()), orig)
        self.call('collect', self.single, '--finish', cli=self.dispatch)
        self.assertFalse(blocks.exists())
        self.assertFalse((self.main / '.owner-mode').exists())

    def test_unapproved_tree_and_borrowed_parent(self):
        self.call('start', 'upgrade')
        b = self.brief('one')
        self.call('assign', b, '--at', self.tree, '--to', 'reader', ok=False)
        self.call('assign', b, '--at', self.main, '--to', 'missing', ok=False)
        self.assertFalse((self.home / 'creates').exists())
        blocks = self.home / 'blocks'
        blocks.write_text('["block:p"]')
        self.call('assign', b, '--at', self.main, '--to', 'reader', '--session', 'session:s', '--block', 'block:p')
        self.call('collect', b)
        self.call('collect', self.folder, '--finish')
        self.assertIn('block:p', json.loads(blocks.read_text()))
        self.assertFalse((self.home / 'creates').exists())

    def test_frozen_review_and_later_command(self):
        self.call('start', 'upgrade', '--repo', self.hub)
        b = self.brief('review')
        self.call('assign', b, '--at', self.tree, '--to', 'reader', '--review', self.git('rev-parse', 'HEAD'))
        (self.tree / 'new').write_text('appeared after dispatch')
        self.assertIn('需复核', self.call('collect', b))
        report = json.loads(b.with_suffix('.json').read_text())
        self.assertTrue(report['candidate_changed'])
        job = self.home / report['task']
        job.write_text(json.dumps(dict(json.loads(job.read_text()), command_id='unexpected')))
        self.call('collect', self.folder, '--finish', ok=False)
        self.assertEqual(len(json.loads((self.home / 'blocks').read_text())), 2)

    def test_unscoped_legacy_show(self):
        self.call('start', 'upgrade')
        b = self.brief('before')
        (self.home / 'ledger').write_text(
            json.dumps(dict(op='job.launch', job_id='job-legacy', detail=dict(brief=str(b)))) + '\n'
        )
        (self.home / 'job-legacy').write_text(json.dumps(dict(status='running', workdir=str(self.main))))
        self.assertIn('job-legacy running', self.call('show', 'upgrade'))

    def test_no_overwrite_or_relabel(self):
        self.call('start', 'upgrade')
        b = self.brief('one')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        b.write_text('replaced')
        self.call('collect', b, ok=False)
        self.call('assign', b, '--at', self.main, '--to', 'reader', ok=False)
        self.assertFalse(b.with_suffix('.json').exists())
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_failure_to_create_has_no_phantom_state(self):
        self.call('start', 'upgrade', '--repo', self.hub)
        self.call(
            'assign', self.brief('first'), '--at', self.tree, '--to', 'reader', ok=False, PATH='/usr/bin:/bin'
        )
        self.assertFalse((self.home / 'creates').exists())

    def test_verified_unstarted_does_not_keep_writer(self):
        self.call('start', 'upgrade')
        stub = self.home / 'rex-pack'
        stub.write_text(
            stub.read_text().replace(
                "            save('blocks',[*read('blocks'),b])",
                """            if os.getenv('UNTRUSTED'):
                row.update(status='blocked',block_id=None,command_id=None,detail='folder is untrusted')
                save(j,row)
                emit(row,10)
            save('blocks',[*read('blocks'),b])""",
            )
        )
        msg = self.call(
            'assign', self.brief('blocked'), '--at', self.main, '--to', 'reader', UNTRUSTED='1', ok=False
        )
        self.assertIn('信任', msg)
        self.assertIn('未启动', self.call('show', 'upgrade'))
        b = self.brief('approved')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.call('collect', b)
        self.call('collect', self.folder, '--finish')

    def test_do_not_follow_worker_moved_to_another_pane(self):
        self.call('start', 'upgrade')
        b = self.brief('one')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.call('collect', b)
        job = next(self.home.glob('job-*'))
        job.write_text(json.dumps(dict(json.loads(job.read_text()), block_id='block:stranger')))
        (self.home / 'blocks').write_text('["block:p","block:stranger"]')
        self.call('collect', self.folder, '--finish', ok=False)
        self.assertTrue((self.home / 'blocks').exists())

    def test_no_silent_rebind_on_new_server(self):
        self.call('start', 'upgrade')
        b = self.brief('one')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.call('collect', b, INSTANCE='other', ok=False)
        self.assertFalse(b.with_suffix('.json').exists())

    def test_live_send_ledger_omits_parent(self):
        self.call('start', 'upgrade')
        b = self.brief('one')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.call('collect', b)
        stub = self.home / 'rex-pack'
        stub.write_text(stub.read_text().replace("owner_pane='block:p'", 'owner_pane=None'))
        fix = self.brief('fix')
        self.call('assign', fix, '--continue', 'one')
        self.call('collect', fix)

    def test_scope_and_read_only_show(self):
        self.call('start', 'upgrade')
        self.assertIn('未登记', self.call('show', self.folder))
        one = self.brief('one')
        self.call('assign', one, '--at', self.main, '--to', 'reader')
        records = self.home / '.local/state/owner-stack/dispatch'
        before = {p: p.read_bytes() for p in records.iterdir()}
        self.assertIn('待收件', self.call('show', one))
        self.assertEqual(before, {p: p.read_bytes() for p in records.iterdir()})
        self.call('collect', one, cli=self.dispatch, ok=False)
        self.call(
            'assign',
            self.brief('another', self.single),
            '--at',
            self.main,
            '--to',
            'reader',
            cli=self.dispatch,
            ok=False,
        )
        self.assertEqual(len((self.home / 'ledger').read_text().splitlines()), 1)

    def test_pending_request_prevents_collection(self):
        self.call('start', 'upgrade')
        b = self.brief('paused')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        stub = self.home / 'rex-pack'
        stub.write_text(
            stub.read_text().replace('job=read(args[1])', "job=read(args[1]),requests=[dict(kind='permission')]")
        )
        self.assertIn('待', self.call('show', self.folder))
        self.call('collect', b, ok=False)
        self.assertFalse(b.with_suffix('.json').exists())

    def test_show_detects_receipt_replacement(self):
        self.call('start', 'upgrade')
        b = self.brief('done')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        self.call('collect', b)
        b.with_suffix('.json').write_text('{}')
        self.assertIn('待核实', self.call('show', self.folder))
        self.call('collect', self.folder, '--finish', ok=False)

    def test_suspicious_completed_job_stays_open(self):
        self.call('start', 'upgrade')
        b = self.brief('done')
        self.call('assign', b, '--at', self.main, '--to', 'reader')
        job = next(self.home.glob('job-*'))
        original = json.loads(job.read_text())
        for override in [
            dict(requests=[dict(kind='permission')]),
            dict(held_for_inspection=True),
            dict(provider='other'),
            dict(worker_name='unexpected'),
        ]:
            with self.subTest(override=override):
                job.write_text(json.dumps(dict(original, **override)))
                self.call('collect', b, ok=False)
                self.assertFalse(b.with_suffix('.json').exists())

    def test_missing_location_requires_rechecking_the_latest_round(self):
        self.call('start', 'upgrade')
        first = self.brief('first')
        self.call('assign', first, '--at', self.main, '--to', 'reader')
        self.call('collect', first)
        job = next(self.home.glob('job-*'))
        old = json.loads(job.read_text())
        (self.home / 'blocks').unlink()
        job.write_text(json.dumps(dict(old, command_id='external', status='running')))
        second = self.brief('second')
        self.call('assign', second, '--at', self.main, '--to', 'reader', ok=False)
        self.assertEqual((self.home / 'creates').read_text().splitlines(), ['create'])
        job.write_text(json.dumps(dict(old, block_id=None)))
        self.call('assign', second, '--at', self.main, '--to', 'reader')
        self.assertEqual((self.home / 'creates').read_text().splitlines(), ['create', 'create'])

    def test_cannot_replace_missing_local_batch_binding(self):
        self.call('start', 'upgrade')
        private = self.home / '.local/state/owner-stack/dispatch'
        next(private.glob('*.json')).unlink()
        self.call('assign', self.brief('other'), '--at', self.main, '--to', 'reader', ok=False)
        self.assertFalse((self.home / 'creates').exists())

    def test_creation_reply_lost_cannot_claim_an_existing_session(self):
        self.call('start', 'upgrade')
        stub = self.home / 'rex'
        stub.write_text(
            stub.read_text().replace(
                "        emit(dict(session_id='session:s',initial_windows=",
                "        sys.exit(124)\n        emit(dict(session_id='session:s',initial_windows=",
            )
        )
        self.call('assign', self.brief('first'), '--at', self.main, '--to', 'reader', ok=False)
        self.assertIn('待核实', self.call('show', self.folder))
        self.call('assign', self.brief('second'), '--at', self.main, '--to', 'reader', ok=False)
        self.call('collect', self.folder, '--finish', ok=False)
        self.assertEqual((self.home / 'creates').read_text().splitlines(), ['create'])
        self.assertTrue((self.home / 'blocks').exists())

    def test_no_fallback_on_missing_service_identity(self):
        self.git('config', '--global', '--unset', 'ownerStack.platform')
        out = self.call('people', self.single, cli=self.dispatch, INSTANCE='', ok=False)
        self.assertIn('核对执行服务', out)

    def test_untracked_mode_change_during_review(self):
        self.call('start', 'upgrade', '--repo', self.hub)
        file = self.tree / 'local'
        file.write_text('local')
        file.chmod(0o600)
        review = self.brief('review')
        self.call('assign', review, '--at', self.tree, '--to', 'reader', '--review', self.git('rev-parse', 'HEAD'))
        file.chmod(0o700)
        self.assertIn('需复核', self.call('collect', review))


if __name__ == '__main__':
    unittest.main()
