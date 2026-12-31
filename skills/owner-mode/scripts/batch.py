"""Bind a batch once and preserve original dispatch and result evidence."""
import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parents[2] / 'setup-owner-stack/scripts'


def git(*args, cwd=None):
    return subprocess.check_output(['git', *args], cwd=cwd, text=True).rstrip('\n')


def own_root(cwd=None):
    return Path(git('worktree', 'list', '--porcelain', '-z', cwd=cwd).split('\0', 1)[0].removeprefix('worktree '))


def main_root(cwd=None):
    """主检出的路径；子模块的工作树归到它所在的主仓库。"""
    root = own_root(cwd)
    common = git('rev-parse', '--path-format=absolute', '--git-common-dir', cwd=root)
    bound = subprocess.run(['git', 'config', '--get', 'core.worktree'], cwd=root, capture_output=True, text=True)
    checkout = Path(common, bound.stdout.rstrip('\n')) if bound.returncode == 0 else root
    parent = git('rev-parse', '--show-superproject-working-tree', cwd=checkout) if checkout.is_dir() else ''
    return main_root(parent) if parent else root.resolve(strict=True)


def component(name):
    if not name or name in ('.', '..') or Path(name).name != name:
        raise argparse.ArgumentTypeError('需要单个名称，不能带路径')
    return name


def preference():
    result = subprocess.run(['git', 'config', '--global', '--no-includes', '-z', '--get-all', 'ownerStack.platform'],
                            capture_output=True, text=True)
    if result.returncode == 1:
        sys.exit('未设置平台。核实本批选择或唯一可信宿主后传 --platform。')
    result.check_returncode()
    values = result.stdout.split('\0')[:-1]
    if len(values) != 1 or values[0] not in ('rex', 'paseo'):
        sys.exit('全局平台偏好无效或冲突，请检查 git config --global --get-all ownerStack.platform')
    return values[0]


def exclude_batches(root):
    if git('ls-files', '--', '.owner-mode', cwd=root):
        sys.exit('批次目录包含已跟踪内容，请先核实')
    exclude = Path(git('rev-parse', '--path-format=absolute', '--git-path', 'info/exclude', cwd=root))
    if exclude.is_symlink() or exclude.parent.is_symlink():
        sys.exit('不能自动修改软链指向的 Git 排除文件')
    rule = b'/.owner-mode/'
    if not exclude.exists() or rule not in exclude.read_bytes().splitlines():
        exclude.parent.mkdir(exist_ok=True)
        with exclude.open('ab') as output:
            output.write(b'\n' + rule + b'\n')
    git('check-ignore', '-q', '--', '.owner-mode/platform', cwd=root)


def changed_files(task, work):
    """这一轮开始以来工作树变了哪些文件，含未提交和新建的；rex-pack 没留下可靠的起点时返回 None。"""
    quiet = ('git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false')
    try:
        log = subprocess.run(['rex-pack', 'log', '--job', task, '--json'], cwd=work, capture_output=True, check=True)
        rounds = [row for row in json.loads(log.stdout)
                  if row['op'] in ('job.launch', 'job.send') and not row['detail'].get('steered')]
        if not rounds or rounds[-1]['outcome'] != 'ok' or not rounds[-1]['detail'].get('tree'):
            return None
        with tempfile.TemporaryDirectory() as scratch:
            # 在索引副本里登记，不动用户的暂存区。
            index = Path(scratch) / 'index'
            shutil.copyfile(git('rev-parse', '--path-format=absolute', '--git-path', 'index', cwd=work), index)
            env = dict(os.environ, GIT_INDEX_FILE=str(index))
            subprocess.run([*quiet, 'add', '--all'], cwd=work, env=env, capture_output=True, check=True)
            now = subprocess.check_output([*quiet, 'write-tree'], cwd=work, env=env, text=True).strip()
        fields = subprocess.check_output(
            [*quiet, 'diff-tree', '-r', '-z', '--no-renames', '--name-status', rounds[-1]['detail']['tree'], now],
            cwd=work).decode('utf-8', 'replace').split('\0')[:-1]
        return [f'{kind} {path}' for kind, path in zip(fields[::2], fields[1::2])]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def rex_report(task, work):
    """读取本票工作树里已完成的一轮。"""
    def rex_pack(*args):
        return subprocess.check_output(['rex-pack', *args], cwd=work).decode('utf-8')

    def status():
        return json.loads(rex_pack('status', task))['job']

    job = status()
    if job['status'] != 'done':
        sys.exit(f"本轮状态是 {job['status']}，不是 done，不收报告")
    if Path(git('rev-parse', '--show-toplevel', cwd=job['workdir'])).resolve() != Path(work).resolve():
        sys.exit(f"任务的工作目录是 {job['workdir']}，不在当前工作树")
    raw = rex_pack('result', task, '--keep')
    # 编号和正文分两次读，中间可能换了一轮；编号没变、也没有追加在途，正文才是这一轮的。
    after = status()
    if (after['command_id'], after['status']) != (job['command_id'], 'done') or after.get('pending_command_id'):
        sys.exit('读取期间任务进入了新的一轮，没有收报告，请重新核对')
    return raw, dict(round=job['command_id'], turn=job['turn'], changed=changed_files(task, work))


def close_pane(task, command):
    """收据已存好才收起；收不起来只说原因，不影响收据。"""
    done = subprocess.run(['rex-pack', 'cleanup', task, '--done', '--if-reopenable', command],
                          capture_output=True, text=True)
    try:
        row = json.loads(done.stdout)[0]
        pane, reason = row['pane'], row['reason']
    except (ValueError, LookupError, TypeError):
        pane, reason = None, done.stderr.strip() or f'rex-pack 退出 {done.returncode}'
    print('窗格已收起，send 会接着原对话' if pane == 'closed' else f'窗格没有收起：{reason}')


def receipts(current):
    """本脚本存下的收据；批次目录里的其他 JSON 不算，读不懂的也跳过。"""
    saved = {}
    for path in sorted(current.glob('*.json')):
        try:
            entry = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(entry, dict) and {'platform', 'task', 'cwd', 'branch', 'head', 'raw'} <= entry.keys():
            saved[path.stem] = entry
    return saved


@contextmanager
def receipt_slot(current, entry):
    # 同一轮可能用不同文件名交回，锁住批次而非目标文件。
    with (current / 'platform').open() as binding:
        fcntl.flock(binding, fcntl.LOCK_EX)
        count = 1
        for previous, saved in receipts(current).items():
            if (saved.get('serverId'), saved['task']) != (entry.get('serverId'), entry['task']):
                continue
            if 'round' in entry and saved.get('round') == entry['round']:
                sys.exit(f'这一轮已收在 {previous}.json')
            count += 1
        yield count


def save_receipt(current, name, entry):
    with receipt_slot(current, entry) as count:
        with (current / (name + '.json')).open('x', encoding='utf-8') as output:
            json.dump(entry, output, ensure_ascii=False, indent=2)
        return count


def show_board(current):
    board = current / 'board.md'
    age = f'{(time.time() - board.stat().st_mtime) / 3600:.1f} 小时前改过' if board.exists() else '还没写'
    print(f'看板 board.md：{age}')


def show(platform, root, current):
    """兼容旧批次，按简报和原有收据找回任务。"""
    show_board(current)
    saved = receipts(current)
    for name, entry in saved.items():
        print(f"收据 {name}：{entry['task']} {entry['branch']}@{entry['head'][:7]}")
    if platform != 'rex':
        return

    def rex_pack(*args):
        return json.loads(subprocess.check_output(['rex-pack', *args], cwd=root, stderr=subprocess.PIPE))

    try:
        briefs = {row['job_id']: (row['detail'] or {}).get('brief')
                  for row in rex_pack('log', '--all', '--json') if row['op'] == 'job.launch' and row['job_id']}
    except (OSError, subprocess.SubprocessError, ValueError):
        print('派单日志暂不可读，状态未知')
        return
    print('任务，按批次目录里的派单文件和收据认：')
    mine = [task for task, brief in briefs.items() if brief and current in Path(brief).parents]
    tasks = dict.fromkeys(mine + [entry['task'] for entry in saved.values()])
    try:
        jobs = {job['id']: job for job in rex_pack('ls', '--all')}
    except (OSError, subprocess.SubprocessError, ValueError):
        print('rex-pack ls --all 不可用，按本批已知任务查询')
        jobs = None
    for task in tasks:
        rounds = [entry.get('round') for entry in saved.values() if entry['task'] == task]
        try:
            job = jobs.get(task) if jobs is not None else rex_pack('status', task)['job']
        except (OSError, subprocess.SubprocessError, ValueError, LookupError):
            print(f'  {task} 状态待核实')
            continue
        if job is None:
            print(f'  {task} 已清理，收了 {len(rounds)} 份报告')
            continue
        unread = '，本轮未收' if job['status'] == 'done' and job['command_id'] not in rounds else ''
        print(f"  {task} {job['status']}，收了 {len(rounds)} 份报告{unread}，{work_state(job['workdir'])}")


@lru_cache(maxsize=None)
def work_state(work):
    if not Path(work).is_dir():
        return f'{work} 已不在'
    try:
        dirty = '，有未提交' if git('status', '--porcelain', cwd=work) else ''
        return f"{git('branch', '--show-current', cwd=work)}@{git('rev-parse', 'HEAD', cwd=work)[:7]}{dirty}，{work}"
    except subprocess.SubprocessError:
        return f'{work} 不是 Git 工作树'


def shared():
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SHARED_DIR))
    import dispatch
    return dispatch


def managed():
    dispatch = shared()
    args = dispatch.arguments(sys.argv[1:])
    directory = args.target if args.target.is_dir() else args.target.parent
    root = main_root()
    if directory.parent != root / '.owner-mode' and directory.parent != own_root().resolve() / '.owner-mode':
        sys.exit('需要当前主仓的批次目录或其内的简报')
    binding = directory / 'platform'
    if (binding.is_symlink() or (directory.parent.parent / '.paseo-owner' / directory.name).exists()
            or not git('check-ignore', '--', str(directory), cwd=directory.parent.parent)):
        sys.exit('批次路径无效')
    platform = binding.read_text().strip()
    if args.command == 'show':
        show_board(directory)
    dispatch.run(args, directory, platform, receipt=receipt_slot, changes=changed_files, root_of=main_root)


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else None
    if action in ('people', 'assign', 'collect') or (
            action == 'show' and len(sys.argv) > 2 and '/' in sys.argv[2]):
        return managed()
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        '派单入口使用批次目录 B。people B、assign B/简报.md --at 工作树 --to 人选、'
        'show B、collect B/简报.md --wait、collect B --finish。'))
    commands = parser.add_subparsers(dest='command', required=True)
    start = commands.add_parser('start', help='从当前主仓开批')
    for action, purpose in [('people', '查看可用人选'), ('assign', '派单或续做'), ('collect', '收件或结项')]:
        commands.add_parser(action, help=purpose)
    start.add_argument('--platform', choices=['rex', 'paseo'])
    start.add_argument('--repo', action='append', default=[], type=Path, help='追加获准仓库，可重复指定')
    record = commands.add_parser('record', help='手工旧单留证')
    record.add_argument('--task', required=True)
    record.add_argument('--name', type=component, required=True)
    record.add_argument('--source', type=Path, help='rex 批次省略时按任务 ID 向 rex-pack 取本轮报告')
    record.add_argument('--expected-head')
    record.add_argument('--paseo-round', nargs=4, metavar=('SERVER', 'PROJECT', 'WORKSPACE', 'INPUT'),
                        help='记录已核实的 Paseo 来源和本轮输入标识，不代查日志')
    for command in (start, commands.add_parser('show', help='按批次名、目录或简报核对'), record):
        command.add_argument('batch', type=component)
    args = parser.parse_args()
    # 以前在子模块里开的批次在子模块自己的位置，先认它，不另开同名的。
    root = own_root().resolve(strict=True)
    if not any((root / folder / args.batch).exists() for folder in ('.owner-mode', '.paseo-owner')):
        root = main_root()
    if git('rev-parse', '--is-bare-repository', cwd=root) != 'false':
        sys.exit('需要非裸仓库的主检出')
    current = root / '.owner-mode' / args.batch
    legacy = root / '.paseo-owner' / args.batch
    if any(path.is_symlink() or path.parent.is_symlink() for path in (current, legacy)):
        sys.exit('批次路径不能是软链')
    binding = current / 'platform'
    if args.command == 'start':
        platform = args.platform or preference()
        if legacy.exists() or current.exists():
            sys.exit('已有批次，先用 show 对账')
        roots = [str(root), *(str(main_root(repo.resolve(strict=True))) for repo in args.repo)]
        exclude_batches(root)
        current.mkdir(parents=True, mode=0o700)
        with binding.open('x') as output:
            output.write(platform + '\n')
        if args.repo or (SHARED_DIR / 'dispatch.py').is_file():
            try:
                shared().store.initialize(current, platform, roots)
            except (OSError, ValueError, ImportError):
                binding.unlink()
                current.rmdir()
                raise
    if legacy.is_dir() and not current.exists():
        if args.command != 'show':
            sys.exit('旧批次沿用原看板和收据，不迁移')
        print(f'paseo {legacy} (legacy)')
        return
    if binding.is_symlink():
        sys.exit('批次绑定不能是软链')
    platform = binding.read_text().strip()
    if legacy.exists() or platform not in ('rex', 'paseo'):
        sys.exit('批次绑定冲突或损坏，请核对原任务')
    print(platform, current)
    if args.command == 'show':
        if (SHARED_DIR / 'dispatch.py').is_file():
            dispatch = shared()
            path = dispatch.store.location(current)
            if path.exists() and (state := dispatch.read(path)) and (state['tasks'] or state.get('place')):
                show_board(current)
                return dispatch.run(dispatch.arguments(['show', str(current)]), current, platform, root_of=main_root)
        show(platform, root, current)
    if args.command == 'record':
        git('check-ignore', '-q', '--', str(current), cwd=root)
        work = git('rev-parse', '--show-toplevel')
        head = git('rev-parse', 'HEAD')
        if args.expected_head and args.expected_head != head:
            sys.exit('HEAD 与预期不符')
        if args.paseo_round and (platform != 'paseo' or not args.source or not all(v.strip() for v in args.paseo_round)):
            sys.exit('--paseo-round 需要 Paseo 批次、完整来源和 --source')
        if args.source:
            raw, origin = args.source.read_bytes().decode('utf-8'), dict(source=str(args.source.resolve()))
            if args.paseo_round:
                server, project, workspace, prompt = args.paseo_round
                origin.update(serverId=server, projectId=project, workspaceId=workspace, round=prompt)
        elif platform == 'rex':
            raw, origin = rex_report(args.task, work)
        else:
            sys.exit('paseo 批次需要 --source')
        if not raw.strip() or not args.task.strip():
            sys.exit('缺少原始报告或任务 ID')
        entry = dict(platform=platform, task=args.task, cwd=work, branch=git('branch', '--show-current'),
                     head=head, **origin, raw=raw)
        count = save_receipt(current, args.name, entry)
        if 'changed' in entry:
            files = entry['changed']
            print('本轮改动:', '未知，请自己核对差异' if files is None else ', '.join(files) or '无')
        if platform == 'rex' and 'round' in entry:
            close_pane(args.task, entry['round'])
        if count > 1:
            print(f'这是该任务收下的第 {count} 份报告。还没收拢就先查历次修复共同依赖的前提，再决定改设计、换人或按授权拆出。')


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError, ImportError) as error:
        sys.exit(str(error))
