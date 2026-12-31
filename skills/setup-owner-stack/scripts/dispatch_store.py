"""Private per-record state, real worktree identity and writer exclusion."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import uuid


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
    for key in ('GIT_INDEX_FILE', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR'):
        require(key not in os.environ, f'{key} 覆盖 Git 工作树或索引，取消该变量后重试')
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


def candidate_files(work):
    root = Path(work).resolve(strict=True)
    checked = {root}
    for name in git(work, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split('\0')[:-1]:
        path = root / name
        if path.parent not in checked:
            # A tracked directory may have been replaced by a symlink.
            try:
                resolved = path.parent.resolve()
            except RuntimeError as exc:
                raise ValueError(f'候选路径含循环软链 {name}') from exc
            require(resolved == path.parent, f'候选路径经过软链 {name}')
            checked.add(path.parent)
        yield name, path


def snapshot(work):
    """Compare Git layers and what a worker can actually read and execute."""
    # Older digests omitted tracked bytes. Treat in-flight legacy reviews as changed.
    h = hashlib.sha256(b'candidate-v2\0')
    h.update(git(work, 'rev-parse', 'HEAD').encode())
    for flags in (['--cached'], []):
        diff = ['git', 'diff', '--no-ext-diff', '--no-textconv', '--binary', *flags]
        h.update(hashlib.sha256(subprocess.check_output(diff, cwd=work)).digest())
    # Git can normalize line endings and ignore mode changes even on a clean tree.
    for name, path in candidate_files(work):
        h.update(os.fsencode(name) + b'\0')
        try:
            mode = path.lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            h.update(b'missing\0')
            continue
        h.update(str(mode).encode() + b'\0')
        if stat.S_ISDIR(mode):
            # Gitlinks and files replaced by directories. Git tracks the gitlink itself.
            continue
        if stat.S_ISLNK(mode):
            h.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
        else:
            require(stat.S_ISREG(mode), f'无法核实候选中的特殊文件 {path}')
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
        with lock(path.parent / 'writers.lock'):
            # A finished batch can be replaced, but its worker may still wake up.
            if path.exists():
                path.rename(path.with_name(f'finished-{uuid.uuid4().hex}.json'))
            write(path, record)


def settled(row):
    # This round needs no more collection. Its worker may still wake up.
    return row.get('receipt') or row.get('unstarted') or row.get('stopped')


def latest_tasks(state):
    """A follow-up supersedes its previous command on the same worker."""
    session = state.get('place', {}).get('session')
    # A continuation borrows the old task ID before sending. It cannot supersede that round yet.
    return {
        r['task']: r
        for r in state['tasks'].values()
        if r.get('task') and r.get('session') == session and r.get('delivery') not in ('preparing', 'unsent')
    }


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
    used = False
    with lock(path.parent / 'writers.lock'):
        for other in path.parent.glob('*.json'):
            record = read(other)
            retained_tasks = retained(record)
            for key, prior in record['tasks'].items():
                previous = prior.get('checkout', {})
                current = row['checkout']
                require(prior.get('preparing') != row['cwd'], '隔离工作树正在准备，不能重复派单')
                if (
                    prior['cwd'] != row['cwd']
                    and previous.get('directory') != current['directory']
                    and previous.get('admin') != current['admin']
                ):
                    continue
                if prior.get('unstarted'):
                    continue
                used = True
                if row.get('prior'):
                    require(
                        other == path and prior.get('task') == row['task'],
                        '此工作树曾分给不同任务，不能原地续做，请用新简报另派',
                    )
                if settled(prior):
                    if retained_tasks.get(prior.get('task')) is prior:
                        recheck.append((record['platform'], record['place'], prior))
                    continue
                require(
                    row.get('candidate')
                    and previous == current
                    and row['candidate'] == prior.get('candidate'),
                    f'{key} 仍占用这棵工作树，先核实或收件',
                )
        if used and not row.get('prior'):
            root = (Path.home() / '.local/share/owner-stack/worktrees').resolve()
            require(not root.is_relative_to(row['cwd']), '隔离目录位于原工作树内，不能派单')
            row['preparing'] = str(root / uuid.uuid4().hex)
        state['tasks'][name] = row
        write(path, state)
    return recheck


def verify_links(work):
    # A copied absolute link can silently send writes back to the original checkout.
    for name, path in candidate_files(work):
        if path.is_symlink():
            try:
                inside = not os.path.isabs(os.readlink(path)) and path.resolve().is_relative_to(work)
            except RuntimeError:
                inside = False
            require(inside, f'软链 {name} 无法保证写入隔离，请核实工作区')


def isolate(row, state, root_of):
    """Copy the chosen Git state without sharing files, index or branch with the old worker."""
    src = row['cwd']
    dest = Path(row['preparing'])
    verify_checkout(row, state, root_of)
    head = git(src, 'rev-parse', 'HEAD')
    original = snapshot(src)
    verify_links(src)
    require(not git(src, 'ls-files', '-u'), '原工作树存在未解决冲突，不能隔离派单')
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest.mkdir(mode=0o700)
    require(dest.resolve() == dest, '隔离路径已变化')
    print(f'正在创建独立工作树 {dest}，基于 {head}', flush=True)
    # Never reset, stash, clean, or modify the source index. Copy each layer separately.
    git(src, '-c', 'core.hooksPath=/dev/null', 'worktree', 'add', '--quiet', '--detach', str(dest), head)
    identity = checkout(str(dest), state, root_of)
    require(
        identity['repo'] == row['checkout']['repo'] and identity['admin'] != row['checkout']['admin'],
        '隔离工作树不属于原仓库或仍共用索引',
    )
    for flags in (['--cached'], []):
        delta = subprocess.check_output(
            [
                'git',
                '-C',
                src,
                'diff',
                *flags,
                '--binary',
                '--full-index',
                '--no-ext-diff',
                '--no-textconv',
                '--no-renames',
                '--src-prefix=a/',
                '--dst-prefix=b/',
                '--',
            ]
        )
        if delta:
            subprocess.run(
                ['git', '-C', dest, 'apply', '--whitespace=nowarn', *(['--index'] if flags else [])],
                input=delta,
                check=True,
            )
    for name in git(src, 'ls-files', '-zo', '--exclude-standard').split('\0')[:-1]:
        source, copy = Path(src) / name, dest / name
        require(copy.parent.resolve().is_relative_to(dest), '副本路径越界')
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            copy.symlink_to(os.readlink(source))
        else:
            require(source.is_file(), f'无法复制特殊文件 {source}')
            with source.open('rb') as inp, copy.open('xb') as out:
                shutil.copyfileobj(inp, out)
            shutil.copymode(source, copy)
    verify_checkout(row, state, root_of)
    require(snapshot(src) == original == snapshot(str(dest)), '复制期间候选变化或无法完整复制，暂停派单')
    row['source'] = {'cwd': src, 'checkout': row['checkout'], 'head': head, 'snapshot': original}
    row.update(cwd=row.pop('preparing'), checkout=identity)
