"""Private per-record state, real worktree identity and writer exclusion."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(work, *args):
    return subprocess.check_output(['git', '-C', work, *args]).decode().rstrip('\n')


def main_checkout(work):
    return str(Path(git(work, 'worktree', 'list', '--porcelain', '-z').split('\0')[0][9:]).resolve(strict=True))


def file_id(path):
    stat = Path(path).stat()
    return [stat.st_dev, stat.st_ino]


def repository(work):
    return file_id(git(work, 'rev-parse', '--path-format=absolute', '--git-common-dir'))


def checkout(work, state, root_of):
    """Paths locate checkouts. The common Git directory and worktree admin directory identify them."""
    require(Path(git(work, 'rev-parse', '--show-toplevel')).resolve() == Path(work), '请指定工作树根目录')
    if state['roots'] is not None:
        root = str(root_of(work))
        require(
            root in state['roots'] and state.get('authorized', {}).get(root) == repository(root),
            '执行仓库不在原批次授权内，请核实主仓',
        )
    return dict(
        repo=repository(work), admin=file_id(git(work, 'rev-parse', '--absolute-git-dir')), directory=file_id(work)
    )


def verify_checkout(row, state, root_of):
    require(row.get('checkout') == checkout(row['cwd'], state, root_of), '原工作树身份不符，请核实工作区')


def snapshot(work):
    """Include index, tracked delta and untracked files, without modifying the index."""
    h = hashlib.sha256()
    h.update(git(work, 'rev-parse', 'HEAD').encode())
    for flags in (['--cached'], []):
        diff = ['git', 'diff', '--no-ext-diff', '--no-textconv', '--binary', *flags]
        h.update(hashlib.sha256(subprocess.check_output(diff, cwd=work)).digest())
    for name in git(work, 'ls-files', '-zo', '--exclude-standard').split('\0')[:-1]:
        path = Path(work) / name
        h.update(os.fsencode(name) + b'\0')
        h.update(str(path.lstat().st_mode).encode() + b'\0')
        if path.is_symlink():
            h.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
        else:
            require(path.is_file(), f'无法核实候选中的特殊文件 {path}')
            content = hashlib.sha256()
            with path.open('rb') as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    content.update(chunk)
            h.update(content.digest())
    return h.hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def location(directory):
    # Ownership is never inferred from a checkout, a brief or a user-supplied session ID.
    return Path.home() / '.local/state/owner-stack/dispatch' / (digest(os.fsencode(directory)) + '.json')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, data):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as tmp:
        json.dump(data, tmp, ensure_ascii=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


@contextmanager
def lock(path):
    with path.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def new_record(directory, platform, roots=None):
    stat = directory.stat()
    return dict(
        scope=str(directory), directory=[stat.st_dev, stat.st_ino], platform=platform, roots=roots, tasks={}
    )


def initialize(directory, platform, roots):
    path = location(directory)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock(path.with_suffix('.lock')):
        require(not path.exists() or read(path).get('finished'), '同路径旧工作尚未结项，先核实原记录')
        record = new_record(directory, platform, roots)
        record['authorized'] = {root: repository(root) for root in roots}
        write(path, record)


def settled(row):
    # This round needs no more collection. Its worker may still wake up.
    return row.get('receipt') or row.get('unstarted') or row.get('stopped')


def latest_tasks(state):
    """A follow-up supersedes its previous command on the same worker."""
    session = state.get('place', {}).get('session')
    return {r['task']: r for r in state['tasks'].values() if r.get('task') and r.get('session') == session}


def retained(state):
    """Which settled workers must still be checked before another writer is admitted?"""
    if state.get('finished'):
        return {}
    # Paseo keeps the agent. Older Rex receipts recorded the block but not whether it was folded.
    return {
        task: r
        for task, r in latest_tasks(state).items()
        if r.get('stopped')
        or (r.get('receipt') and (state['platform'] == 'paseo' or r.get('open_pane', r.get('block'))))
    }


def reserve(path, state, name, row):
    # Only serialize the check + registration, not the launch or the worker.
    recheck = []
    with lock(path.parent / 'writers.lock'):
        for other in path.parent.glob('*.json'):
            record = read(other)
            if record.get('finished'):
                continue
            retained_tasks = retained(record)
            for key, prior in record['tasks'].items():
                previous = prior.get('checkout', {})
                current = row['checkout']
                if (
                    prior['cwd'] != row['cwd']
                    and previous.get('directory') != current['directory']
                    and previous.get('admin') != current['admin']
                ):
                    continue
                if settled(prior):
                    if retained_tasks.get(prior.get('task')) is prior:
                        recheck.append((record['platform'], record['place'], prior))
                    continue
                require(
                    row.get('candidate') and previous == current and row['candidate'] == prior.get('candidate'),
                    f'{key} 仍占用这棵工作树，先核实或收件',
                )
        state['tasks'][name] = row
        write(path, state)
    return recheck
