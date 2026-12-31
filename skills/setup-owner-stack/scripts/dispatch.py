"""One work record, one platform. Brief names identify immutable rounds."""

import argparse
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode = True

import dispatch_store as store
from dispatch_store import digest, git, main_checkout, read, require, settled, snapshot


def select_platform():
    pref = subprocess.run(
        ['git', 'config', '--global', '--no-includes', '-z', '--get-all', 'ownerStack.platform'],
        capture_output=True,
        text=True,
    )
    if pref.returncode != 1:
        require(pref.returncode == 0 and pref.stdout in ('rex\0', 'paseo\0'), '全局平台偏好冲突或无效')
        return pref.stdout[:-1]
    try:
        import dispatch_rex

        dispatch_rex.identity()
        return 'rex'
    except FileNotFoundError as exc:
        raise ValueError('找不到 rex 命令，服务状态未知，未绑定平台') from exc
    except ConnectionError:
        return 'paseo'


def adapter(platform):
    if platform == 'rex':
        import dispatch_rex as api
    else:
        require(platform == 'paseo', '未识别的执行平台')
        import dispatch_paseo as api
    return api


def people(api):
    rows = api.workers()
    require(rows, '没有可用的人选配置，请先确认配置')
    return rows


def assign(args, api, path, state, save, root_of):
    brief = args.target
    require(brief.is_file() and not brief.is_symlink() and brief.suffix == '.md', '需要记录目录内的 .md 简报文件')
    name = brief.stem
    raw = brief.read_bytes()
    body = raw.decode()
    require(body.strip(), '简报不能为空')
    tasks = state['tasks']
    require(name not in tasks, f'{name} 已登记，先 show 核对，不能重复发送')
    require(not (brief.parent / (name + '.json')).exists(), '同名收据已存在，请换新轮次')
    row = dict(brief=str(brief), digest=digest(raw), delivery='preparing')
    selected = None
    if args.resume:
        old = tasks[args.resume]
        require(
            old.get('receipt') and not args.to and not args.review and not args.at,
            '续做必须已收原单，沿用原人和原目录',
        )
        check_receipt(brief.parent, args.resume, old)
        store.verify_checkout(old, state, root_of)
        require(digest(Path(old['brief']).read_bytes()) == old['digest'], '原简报已变更，暂停续做')
        require(
            not any(
                t.get('prior') == old['round'] and t.get('task') == old['task'] and not t.get('unstarted')
                for t in tasks.values()
            ),
            '原轮次已续做',
        )
        if state['platform'] == 'paseo':
            api.verified_report(old, state['place'])
        else:
            require(api.status(old, state['place'])['status'] == 'done', '原任务不能续做')
        row.update(task=old['task'], prior=old['round'], worker=old['worker'], cwd=old['cwd'])
        row.update({k: old[k] for k in ('provider', 'model', 'mode', 'labels', 'source') if k in old})
    else:
        require(args.to and args.at, '首次派单需要 --at 工作树和 --to 人选')
        matches = [p for p in people(api) if p['id'] == args.to and p.get('installed', True)]
        require(len(matches) == 1, '人选不可用或不唯一，请重新查看 people')
        selected = matches[0]
        previous = state.get('profiles', {}).get(args.to)
        require(not previous or previous == fingerprint(selected), '人选配置发生变化，请重新查看 people')
        row.update(
            worker=args.to,
            cwd=str(args.at.resolve(strict=True)),
            provider=selected['provider'],
            model=selected.get('model'),
        )
    work = row['cwd']
    row['checkout'] = old['checkout'] if args.resume else store.checkout(work, state, root_of)
    if args.review:
        head = git(work, 'rev-parse', 'HEAD')
        require(
            head == git(work, 'rev-parse', '--verify', '--end-of-options', args.review + '^{commit}'),
            '候选版本与送审版本不一致',
        )
        row.update(candidate=snapshot(work), expected=head)
    if state['platform'] == 'paseo':
        api.validate(brief, body, selected)
    previous_writers = store.reserve(path, state, name, row)
    try:
        # Reserve first, then probe outside the global lock. A retained worker may have woken up.
        for platform, place, prior in previous_writers:
            adapter(platform).verify_release(prior, place)
        if 'preparing' in row:
            store.isolate(row, state, root_of)
            work = row['cwd']
            save()
        target = api.prepare(state, save, args, work)
        if target and args.resume:
            require(target == old['target'], '与原任务工作区不一致')
        require(brief.read_bytes() == raw, '派单前简报已变更')
        store.verify_checkout(row, state, root_of)
        if row.get('source'):
            store.verify_links(work)
        if row.get('source') and not args.resume:
            source = row['source']
            store.verify_checkout(source, state, root_of)
            require(snapshot(source['cwd']) == source['snapshot'] == snapshot(work), '隔离派单前候选已变化')
        require(not args.review or snapshot(work) == row['candidate'], '派单前候选已变化')
    except ERRORS:
        del tasks[name]
        save()
        raise
    if target and not args.resume:
        row.update(target=target, labels={'dispatch': uuid.uuid4().hex})
    elif target:
        row['target'] = target
    if state['platform'] == 'rex':
        row['session'] = state['place']['session']
    # After this write a crash cannot prove the request was never sent.
    row['delivery'] = 'attempted'
    save()
    api.assign(row, state['place'], body, save, selected)
    require(brief.read_bytes() == raw, '派发期间简报有变更，需核实原任务')
    save()
    outcome = '已排队，待确认执行' if row.get('queued') else '已派出'
    print(f'{name} {outcome}，执行目录 {work}')


def fingerprint(profile):
    config = {k: v for k, v in profile.items() if k not in ('usage', 'usageReportIds')}
    return digest(json.dumps(config, sort_keys=True).encode())


def check_receipt(directory, name, row):
    path = directory / (name + '.json')
    require(not path.is_symlink() and digest(path.read_bytes()) == row['receipt'], f'{name} 的收据已变更')
    return path


def display(state, api, target, root_of):
    place = state.get('place', {})
    if place.get('owned') and not place.get('parent'):
        print('派单位置创建结果待核实，禁止重建或回收')
    if state.get('finished'):
        print('已结项')
    elif state.get('finishing'):
        print('回收中断，核对后再次结项')
    tasks = state['tasks']
    retained = store.retained(state)
    directory = Path(state['scope'])
    if target != directory:
        require(target.stem in tasks and tasks[target.stem]['brief'] == str(target), '未登记这份简报')
        tasks = {target.stem: tasks[target.stem]}
    if not tasks:
        print('未登记派单')
    for name, row in tasks.items():
        try:
            if row.get('receipt'):
                path = check_receipt(directory, name, row)
                if retained.get(row['task']) is row:
                    api.verify_release(row, place)
                entry = read(path)
                print(
                    name,
                    '已收件',
                    entry['branch'],
                    entry['head'][:10],
                    entry['cwd'],
                    '候选变化，需复核' if row.get('drift') else '',
                )
                continue
            if row.get('delivery') == 'preparing':
                print(name, '派单准备中，若已中断请用 collect 核实', row.get('preparing', row['cwd']))
                continue
            if row.get('unstarted'):
                print(name, '未启动', row['blocked'])
                continue
            if not row.get('stopped'):
                store.verify_checkout(row, state, root_of)
            job = api.status(row, state['place'])
            if job.get('stopped'):
                print(
                    name,
                    job['status'],
                    '已留停写凭据' if row.get('stopped') else job.get('detail') or '已停写，待收取失败凭据',
                )
                continue
            if job['status'] == 'done' and state['platform'] == 'paseo':
                api.verified_report(row, state['place'])
            status = '待收件' if job['status'] == 'done' else job['status']
            print(name, status, job.get('detail') or '', row['cwd'])
        except ERRORS as exc:
            print(name, '待核实', exc)


def candidate_changed(row, state, root_of):
    if snapshot(row['cwd']) != row['candidate']:
        return True
    source = row.get('source')
    if not source:
        return False
    try:
        store.verify_checkout(source, state, root_of)
        return snapshot(source['cwd']) != row['candidate']
    except ERRORS:
        return True


def write_staged(staged, entry):
    staged.seek(0)
    json.dump(entry, staged, ensure_ascii=False, indent=2)
    staged.truncate()
    staged.flush()
    os.fsync(staged.fileno())


@contextmanager
def stage_receipt(target, entry, slot):
    # Retry after publication but before saving the ledger. Never fold twice.
    if target.exists() or target.is_symlink():
        require(not target.is_symlink() and read(target) == entry, '已有其他同名收据')
        yield None
        return
    guard = slot(target.parent, entry) if slot else nullcontext()
    with guard, tempfile.NamedTemporaryFile('w', dir=target.parent, encoding='utf-8') as staged:
        write_staged(staged, entry)
        # A worker may wake during cleanup. Publish only after the caller rechecks it.
        yield staged
        os.link(staged.name, target)


def collect(directory, name, state, api, save, receipt, changes, root_of):
    row = state['tasks'][name]
    if row.get('receipt'):
        print('已收件', check_receipt(directory, name, row))
        return
    work = row['cwd']
    store.verify_checkout(row, state, root_of)
    require(digest(Path(row['brief']).read_bytes()) == row['digest'], '简报与派发时不一致，暂停收件')
    raw, fields = api.verified_report(row, state['place'])
    require(raw.strip() and row.get('round'), '没有可核验的本轮报告')
    save()
    entry = dict(
        platform=state['platform'],
        task=row['task'],
        round=row['round'],
        cwd=work,
        head=git(work, 'rev-parse', 'HEAD'),
        branch=git(work, 'branch', '--show-current'),
        raw=raw,
        brief_sha256=row['digest'],
        **fields,
    )
    source = row.get('source')
    if source:
        entry.update(source_cwd=source['cwd'], source_head=source['head'])
    if row.get('candidate'):
        row['drift'] = candidate_changed(row, state, root_of)
        entry.update(expected_head=row['expected'], candidate_changed=row['drift'])
    if changes and state['platform'] == 'rex':
        entry['changed'] = changes(row['task'], work)
    target = directory / (name + '.json')
    with stage_receipt(target, entry, receipt) as staged:
        if state['platform'] == 'rex':
            if staged:
                try:
                    api.fold(row, state['place'])
                except ERRORS as exc:
                    print('未收窗，保留现场', exc)
            api.verify_release(row, state['place'])
        store.verify_checkout(row, state, root_of)
        if staged and entry.get('candidate_changed') is False and candidate_changed(row, state, root_of):
            row['drift'] = entry['candidate_changed'] = True
            write_staged(staged, entry)
    raw_receipt = target.read_bytes()
    require(not target.is_symlink() and json.loads(raw_receipt) == entry, '收据内容已变化，暂停收件')
    row['receipt'] = digest(raw_receipt)
    save()
    print('已收件', target, '候选变化，需复核' if row.get('drift') else '')


def finish(directory, state, api, save):
    if not state.get('finished'):
        for name, row in state['tasks'].items():
            require(settled(row), f'{name} 未收件，不能结项')
            if not row.get('receipt'):
                continue
            check_receipt(directory, name, row)
        state['finishing'] = True
        save()
        api.finish(state, save)
        state.update(finished=True)
        save()
    print('已结项，保留报告与工作树')


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['people', 'assign', 'show', 'collect'])
    parser.add_argument('target', type=Path, help='工作记录目录，或该目录内的简报')
    parser.add_argument('--platform', choices=['rex', 'paseo'])
    parser.add_argument('--to', help='people 中的人选代号')
    parser.add_argument('--at', type=Path, help='已授权的起点，曾派过单的工作树会复制到独立目录')
    parser.add_argument('--review', metavar='SHA', help='独立评审，记录并复核当前候选')
    parser.add_argument('--continue', dest='resume', metavar='NAME', help='续做已收件的原单，填简报名，省略 .md')
    parser.add_argument('--session', help=argparse.SUPPRESS)
    parser.add_argument('--block', help=argparse.SUPPRESS)
    parser.add_argument('--finish', action='store_true', help='结束该记录的所有委托，确认不再续做时才用')
    parser.add_argument(
        '--confirm-stopped', action='store_true', help='核实本单失败且已停写后，确认缺少回合号的系统错误'
    )
    parser.add_argument(
        '--wait', type=int, nargs='?', const=60, default=0, metavar='SECONDS', help='等待交回，默认 60 秒'
    )
    args = parser.parse_args(argv)
    require(not args.finish or args.command == 'collect', '只有 collect 可以结项')
    require(args.wait >= 0 and (not args.wait or args.command == 'collect' and not args.finish), '等待参数无效')
    require(
        args.command == 'assign'
        or not any((args.session, args.block, args.review, args.resume, args.to, args.at)),
        '委托参数只能用于 assign',
    )
    require(not args.target.is_symlink(), '不接受软链简报或工作目录')
    args.target = args.target.resolve(strict=True)
    if args.confirm_stopped:
        require(
            args.command == 'collect' and args.target.is_file() and not args.finish and not args.wait,
            '确认停写请单独指定 collect 和原简报',
        )
    if args.command == 'people':
        require(args.target.is_dir(), '需要工作记录目录')
    return args


ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError)


def run(args, directory, platform=None, receipt=None, changes=None, root_of=main_checkout):
    path = store.location(directory)

    def validate(state):
        require(
            state['scope'] == str(directory)
            and state['directory'] == store.new_record(directory, '')['directory'],
            '工作记录目录已被替换，保留原绑定',
        )
        require((state['roots'] is None) == (platform is None), '请通过创建此工作记录的入口操作')
        require(all(p in (None, state['platform']) for p in (platform, args.platform)), '原平台与指定平台不符')
        return adapter(state['platform'])

    if args.command == 'show':
        require(path.exists(), '没有本次派单记录')
        state = read(path)
        return display(state, validate(state), args.target, root_of)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + args.wait
    while True:
        panes = []
        with store.lock(path.with_suffix('.lock')):
            if path.exists():
                state = read(path)
            else:
                require(platform is None, '缺少本机绑定，先核实旧单，不能另开位置')
                require(args.command in ('people', 'assign'), '没有本次派单记录')
                state = store.new_record(directory, args.platform or select_platform())
            api = validate(state)

            def save():
                store.write(path, state)

            if args.command == 'people':
                rows = people(api)
                state['profiles'] = {p['id']: fingerprint(p) for p in rows}
                save()
                visible = (
                    'id',
                    'name',
                    'notes',
                    'provider',
                    'model',
                    'modeId',
                    'thinkingOptionId',
                    'effort',
                    'approvals',
                    'speed',
                    'installed',
                    'usage',
                )
                print(
                    json.dumps([{k: p[k] for k in visible if k in p} for p in rows], ensure_ascii=False, indent=2)
                )
                return
            if args.command == 'assign':
                require(not state.get('finishing'), '已进入结项，不能再派单')
                return assign(args, api, path, state, save, root_of)
            if args.finish:
                require(args.target == directory, '结项请指定整个工作记录目录')
                return finish(directory, state, api, save)
            names = (
                [args.target.stem]
                if args.target != directory
                else [k for k, v in state['tasks'].items() if not settled(v)]
            )
            require(names, '没有待收件任务')
            deferred = None
            running = False
            for name in names:
                row = state['tasks'][name]
                require(args.target == directory or str(args.target) == row['brief'], '需要原始简报')
                if row.get('receipt'):
                    require(not args.confirm_stopped, '本轮已收件，不能登记失败')
                    return collect(directory, name, state, api, save, receipt, changes, root_of)
                if row.get('delivery') == 'preparing':
                    # Holding the record lock excludes a live sender. Keep the checkout and platform binding.
                    require(not args.confirm_stopped, '准备中断，不能登记为执行失败')
                    with store.lock(path.parent / 'writers.lock'):
                        work = row.pop('preparing', row['cwd'])
                        row.update(delivery='unsent', unstarted=True, blocked=f'准备中断，未发送，保留现场 {work}')
                        save()
                if row.get('unstarted'):
                    raise ValueError(f'{name} 未启动 {row["blocked"]}')
                job = api.status(row, state['place'])
                if args.confirm_stopped:
                    require(job.get('confirm'), '缺少可人工核实的本轮失败凭据')
                if job['status'] == 'done':
                    return collect(directory, name, state, api, save, receipt, changes, root_of)
                if job.get('stopped'):
                    require(
                        not job.get('confirm') or args.confirm_stopped or row.get('stopped'), job.get('detail')
                    )
                    row['stopped'] = job['stopped']
                    save()
                    raise ValueError(f'{name} {job["status"]}，已记录停写，未收成功报告，允许另派')
                if job['status'] != 'running' or job.get('requests'):
                    reason = f'{name} {job["status"]} {job.get("detail", "")}'
                    if args.target == directory and job.get('auto_wait'):
                        deferred = reason
                        continue
                    raise ValueError(reason)
                running = True
                if job.get('transport') == 'pane':
                    panes.append(row)
            if deferred and not running:
                raise ValueError(deferred)
        require(time.monotonic() < deadline, '仍在执行，稍后用 show 查询')
        if panes:
            api.wait_panes(panes, state['place'], deadline)
        else:
            time.sleep(min(2, max(0, deadline - time.monotonic())))


if __name__ == '__main__':
    try:
        opts = arguments(sys.argv[1:])
        scope = opts.target if opts.target.is_dir() else opts.target.parent
        run(opts, scope)
    except ERRORS as error:
        sys.exit(str(error))
