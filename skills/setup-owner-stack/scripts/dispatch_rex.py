"""Rex CLI adapter. Only local creation receipts confer ownership of a session."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

from dispatch_store import latest_tasks, require, settled

# On macOS a GUI host may omit the app's CLI directory. Only adjust this process.
if sys.platform == 'darwin' and not shutil.which('rex'):
    app = Path.home() / 'Library/Application Support/com.superlogical.rex/RexServer/Versions/Current'
    bin_dir = app / 'Rex Server.app/Contents/MacOS'
    if (bin_dir / 'rex').is_file():
        os.environ['PATH'] = str(bin_dir) + os.pathsep + os.environ.get('PATH', '')


def command(*args, **kwargs):
    p = subprocess.run(args, capture_output=True, timeout=30, **kwargs)
    if p.returncode and args[0] == 'rex' and b'no Rex server is running' in p.stderr:
        raise ConnectionError('派单服务不可达，未自动启动')
    require(not p.returncode, p.stderr.decode(errors='replace').strip() or f'{args[0]} 退出 {p.returncode}')
    return p.stdout.decode()


def rex(*args):
    return json.loads(command('rex', '--autostart=false', *args))


def pack(*args):
    return json.loads(command('rex-pack', *args))


def workers():
    return pack('workers', '--configured')


def identity():
    info = rex('whoami', '--json')
    require(info.get('instance_id'), '无法核对执行服务')
    return info['instance_id']


def blocks(place):
    rows = rex('api', 'call', '-s', place['session'], 'session.list_blocks')['blocks']
    return {b['block_id']: b for b in rows}


def present(sid):
    return any(s['session_id'] == sid for s in rex('session', 'ls', '--json')['sessions'])


def completed_jobs(state, place):
    jobs = []
    for row in latest_tasks(state).values():
        job = status(row, place)
        if row.get('unstarted') or row.get('stopped'):
            continue
        require(row.get('receipt') and job['status'] == 'done', '仍有任务或请求未完成')
        if job.get('block_id'):
            jobs.append(row)
    return jobs


def check(place):
    require(place.get('instance') == identity(), '执行服务已变化，保留原位置')
    require(place.get('parent'), '上次创建结果未知，需先核实原位置')
    info = rex('block', 'inspect', place['parent'], '--json')
    block = info['block']
    require(
        info['session_id'] == place['session']
        and block['block_id'] == place['parent']
        and block['window_id'] == place.get('window', block['window_id']),
        '原派单位置已变化',
    )
    return block['window_id']


def prepare(state, save, args, work):
    """Lock is held by the caller. Never adopt a session by label or focus."""
    explicit = args.session or args.block
    place = state.get('place')
    if explicit:
        require(
            args.session
            and args.session.startswith('session:')
            and args.block
            and args.block.startswith('block:'),
            '指定已有位置需要完整的会话与父窗格 ID',
        )
        if place:
            require((args.session, args.block) == (place.get('session'), place.get('parent')), '不能覆盖本次绑定')
    if place and place.get('owned') and place.get('parent') and not explicit:
        require(place['instance'] == identity(), '执行服务已变化，保留原位置')
        if not present(place['session']):
            require(not args.resume, '原执行者已无法续做，请决定是否交接给新人')
            require(
                all(r['brief'] == str(args.target) or settled(r) for r in state['tasks'].values()),
                '原任务尚未核实，不能另开位置',
            )
            require(not completed_jobs(state, place), '原执行窗格状态尚未核实，不能另开位置')
            place = None
    if not place:
        place = dict(instance=identity(), owned=not explicit)
        if explicit:
            place.update(session=args.session, parent=args.block)
            place['window'] = check(place)
            state['place'] = place
        else:
            key = uuid.uuid4().hex
            state['place'] = place
            place['key'] = key
            save()
            title = f'{Path(work).name} · {Path(state["scope"]).name}'[:72] + ' · ' + key[:6]
            options = dict(
                shell='none', command=['/usr/bin/printf', '%s', title], cwd=work, exit=dict(on_completion=False)
            )
            block = dict(flavor='com.superlogical.terminal.shell', label='Dispatch', options=options)
            body = dict(
                idempotency_key=key,
                label=title,
                initial_windows=[dict(window_label='Dispatch', layout=dict(block=block))],
            )
            reply = rex('api', 'call', 'session.create', json.dumps(body))
            win = reply['initial_windows'][0]
            place.update(session=reply['session_id'], window=win['window_id'], parent=win['block_ids'][0])
        save()
    check(place)
    if not args.resume:
        # Saved with the attempt before launch, while an interrupted read is still recoverable.
        row = state['tasks'][args.target.stem]
        row['launch_label'] = f'{args.target.stem} · {uuid.uuid4().hex[:12]}'
        row['launch_baseline'] = [
            launch_key(event)
            for event in pack('log', '--worktree', work, '--json')
            if event['op'] == 'job.launch' and event.get('path') == work
        ]
    if place['owned']:
        for _ in range(10):
            if exited(place):
                return
            time.sleep(0.05)
        raise ValueError('派单位置尚未就绪，保留现场')


def exited(place):
    return rex('block', 'call', '-b', place['parent'], 'process', '{}').get('last_exit', {}).get('exit_code') == 0


def launch_key(event):
    # Rex records an operation ID before it has a job ID, command or outcome.
    key = event.get('id') or event.get('job_id')
    require(key, '启动记录缺少操作和任务标识，无法核对')
    return key


def ledger(row, place):
    job = row.get('task')
    baseline = row.get('launch_baseline')
    require(job or baseline is not None, '缺少启动前的账本记录，无法唯一找回派单，保留现场，不重发')
    events = pack('log', '--job', job, '--json') if job else pack('log', '--all', '--json')
    for event in events:
        detail = event.get('detail') or {}
        if not (event.get('job_id') and event.get('outcome') == 'ok' and detail.get('command_id')):
            continue
        if row.get('prior'):
            if event.get('op') != 'job.send' or detail.get('steered') or detail['command_id'] != row.get('round'):
                continue
        elif (
            event.get('op') != 'job.launch'
            or detail.get('brief') != row['brief']
            or detail.get('worker') != row['worker']
            or launch_key(event) in (baseline or ())
        ):
            continue
        if job and event['job_id'] != job:
            continue
        # CLI follow-ups have no owner_pane. The original job still attests the parent.
        if event.get('path') != row['cwd'] or (
            not row.get('prior') and event.get('owner_pane') != place['parent']
        ):
            continue
        yield event['job_id'], detail['command_id']


def verify(row, place, job):
    require(
        job['id'] == row['task']
        and job['worker_session'] == place['session']
        and job['worker_parent'] == place['parent']
        and job['workdir'] == row['cwd'],
        '执行位置与本单不符，暂停派单',
    )
    # Another client may have launched an identical brief after our baseline.
    if row.get('launch_label') and 'label' in job:
        require(job['label'] == row['launch_label'], '启动标签与本次派单不符，保留现场，不重发')
    require(not job.get('held_for_inspection'), '任务已被标记为待核实，保留现场')
    require(
        job.get('worker_name') in (None, row['worker'])
        and job.get('provider', row['provider']) == row['provider']
        and (row.get('model') in (None, 'cli-default') or job.get('model', row['model']) == row['model']),
        '实际执行者或模型不符合本单',
    )
    require(
        not row.get('block') or not job.get('block_id') or row['block'] == job['block_id'],
        '执行窗格已变化，保留现场',
    )
    require(
        job.get('command_id') == row.get('round') and not job.get('pending_command_id'),
        '任务轮次变化或仍有待发输入，先核实原任务',
    )


def reconcile(row, place):
    require(not row.get('prior') or row.get('round'), '续发结果不明，不能重复发送')
    matches = list(ledger(row, place))
    require(len(matches) == 1, '无法唯一找回派单，保留现场，不重发')
    task, command_id = matches[0]
    require(not row.get('round') or command_id == row['round'], '简报与执行轮次不符')
    row.update(task=task, round=command_id)


def status(row, place):
    require(place['instance'] == identity(), '原执行服务已变化，不能认领任务')
    if row.get('blocked'):
        job = pack('status', row['task'])['job']
        verify(row, place, job)
        require(
            job['status'] in ('blocked', 'error', 'cancelled')
            and not any(job.get(k) for k in ('sent_at', 'command_id', 'block_id')),
            '原任务可能已启动，保留现场',
        )
        return dict(status='未启动', detail=row['blocked'])
    if not row.get('verified'):
        reconcile(row, place)
    result = pack('status', row['task'])
    job = result['job']
    verify(row, place, job)
    row['verified'] = True
    if job.get('block_id'):
        row['block'] = job['block_id']
        if job['status'] not in ('done', 'error', 'cancelled'):
            info = rex('block', 'inspect', row['block'], '--json')
            require(
                info['session_id'] == place['session'] and info['block']['block_id'] == row['block'],
                '执行窗格不在原位置',
            )
    # Pane requests live in the window. After an answer, only wait can advance the ledger.
    failed = ('cancelled', 'error', 'no_result')
    pane = job.get('transport') == 'pane'
    live = (result.get('pane') or {}).get('state') if pane else None
    if result.get('requests') or job.get('requests') or live == 'blocked':
        job['status'] = '待授权或答复'
    elif pane and 'pane' in result and job['status'] in ('done', *failed):
        gone = not job.get('block_id') and result['pane'] is None
        idle = job.get('block_id') and live in ('idle', 'done') and not result['pane'].get('unreachable')
        require(gone or idle, f'原窗格状态为 {live or "未知"}，未核实停写，保留占用')
    elif job['status'] in ('blocked', 'waiting') and live in ('working', 'idle', 'done', 'error'):
        job.update(status='running', detail='窗格状态已变化，待核实本轮结果')
    elif (
        job.get('transport') == 'host'
        and job['status'] == 'waiting'
        and job.get('wait_reason') == 'usage_limit'
        and result.get('requests') == []
    ):
        job['auto_wait'] = True
    if (
        job['status'] in failed
        and row.get('round')
        and 'block_id' in job
        and job['block_id'] is None
        and 'pending_command_id' in job
        and job['pending_command_id'] is None
    ):
        job['stopped'] = dict(
            status=job['status'], command_id=row['round'], block_id=None, pending_command_id=None
        )
    if row.get('stopped'):
        require(row['stopped'] == job.get('stopped'), '原任务停写状态已变化，暂停结项')
    return job


def wait_panes(panes, place, deadline):
    """Only wait finalizes Pi's report in the ledger. The caller re-reads status under its lock."""
    require(identity() == place['instance'], '服务已变化，不能等待原任务')
    ms = min(2000, int((deadline - time.monotonic()) * 1000))
    require(ms > 0, '仍在执行，稍后用 show 查询')
    tasks = [r['task'] for r in panes]
    result = subprocess.run(
        ['rex-pack', 'wait', *tasks, '--timeout', f'{ms}ms'], capture_output=True, timeout=ms / 1000 + 5
    )
    require(result.returncode in (0, 10, 11, 12, 13, 124), '未确认等待结果，保留原任务')
    rows = json.loads(result.stdout)
    require(len(rows) == len(panes), '等待回执与任务不符')
    for row, job in zip(panes, rows):
        verify(row, place, job)
        require(not job.get('requests'), '待授权或答复')


def assign(row, place, body, save, profile):
    if row.get('prior'):
        args = ['send', row['task'], body]
    else:
        args = [
            'launch',
            '--session',
            place['session'],
            '--block',
            place['parent'],
            '-d',
            row['cwd'],
            '-w',
            row['worker'],
            '--label',
            row['launch_label'],
            '-f',
            row['brief'],
        ]
    result = subprocess.run(['rex-pack', *args], capture_output=True, timeout=90)
    if result.stdout.strip():
        job = json.loads(result.stdout)
        require(not row.get('task') or job.get('id') == row['task'], '续发任务不符')
        row.update(task=job['id'], round=job.get('command_id'), block=job.get('block_id'))
        if not row['round'] and job.get('status') in ('blocked', 'error'):
            row['blocked'] = job.get('detail') or '派单受阻'
            if 'folder is untrusted' in row['blocked']:
                row['blocked'] = f'工作树尚未受信任，请核实目录授权 {row["cwd"]}'
        save()
        verify(row, place, job)
        if row.get('blocked') and not row.get('prior') and status(row, place)['status'] == '未启动':
            row['unstarted'] = True
            save()
            raise ValueError(row['blocked'])
        require(not job.get('steered') and row['round'] and row['round'] != row.get('prior'), '未确认新一轮已启动')
    require(not result.returncode, row.get('blocked') or f'派单返回 {result.returncode}，请先用 show 核对，不重发')
    status(row, place)


def verified_report(row, place):
    job = status(row, place)
    require(job['status'] == 'done', '任务尚未完成')
    text = command('rex-pack', 'result', row['task'], '--keep')
    require(status(row, place)['status'] == 'done', '取报告期间执行状态变化')
    return text, dict(turn=job.get('turn'))


def verify_release(row, place):
    job = status(row, place)
    if row.get('stopped'):
        require(job.get('stopped') == row['stopped'], '原任务停写凭据已变化，保留占用')
    else:
        require(job['status'] == 'done', '原窗格未确认停写，保留占用')


def fold(row, place):
    if not row.get('block'):
        return
    require(place['instance'] == identity(), '执行服务已变化，保留现场')
    block = blocks(place).get(row['block'])
    require(block and not block.get('owner'), '执行窗格已移动或被占用')
    reply = pack('cleanup', row['task'], '--done', '--if-reopenable', row['round'])[0]
    if reply.get('id') != row['task'] or reply.get('pane') != 'closed':
        print('保留原任务至结项', reply.get('reason') or '')


def exclusive(place, expected):
    """An app may subscribe to every session. A connection alone is not focus."""
    require(identity() == place['instance'], '执行服务已切换，停止回收')
    current = blocks(place)
    require(
        set(current) <= expected and not any(b.get('owner') for b in current.values()),
        '发现其他窗格或占用，保留现场',
    )
    clients = rex('client', 'ls', '-s', place['session'], '--json')['clients']
    require(all(c.get('info', {}).get('kind') == 'app' for c in clients), '有其他客户端正在使用，保留现场')
    return current


def finish(state, save):
    place = state.get('place')
    if not place:
        return
    require(place.get('session') and identity() == place['instance'], '原执行服务或位置无法确认')
    sid = place['session']
    parent = place['parent']
    if place['owned'] and not present(sid):
        require(
            not completed_jobs(state, place) and identity() == place['instance'],
            '原执行窗格状态尚未核实，保留现场',
        )
        return
    if not place.get('closing'):
        check(place)
        jobs = completed_jobs(state, place)
        if place['owned']:
            require(exited(place), '父窗格仍在使用')
            exclusive(place, {parent, *(r['block'] for r in jobs)})
        for row in jobs:
            require(status(row, place)['status'] == 'done', '任务已变化')
            actual = blocks(place).get(row['block'])
            require(actual and not actual.get('owner'), '执行窗格已移动或被占用，保留现场')
            out = pack('cleanup', row['task'], '--done')[0]
            require(out.get('id') == row['task'] and out.get('pane') == 'closed', '未确认收窗，保留现场')
        if not place['owned']:
            return
        require(set(exclusive(place, {parent})) == {parent} and exited(place), '派单位置发生变化')
        place['closing'] = True
        save()
    if parent in exclusive(place, {parent}):
        check(place)
        require(exited(place), '父窗格仍在使用')
        command('rex', '--autostart=false', 'block', 'close', '-s', sid, '-w', place['window'], parent)
    require(not rex('window', 'ls', '-s', sid, '--json')['windows'], '仍有窗口，保留现场')
    exclusive(place, set())
    command('rex', '--autostart=false', 'kill', sid)
    require(not present(sid), '位置尚未释放')
