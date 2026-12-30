"""Local Paseo MCP for an external caller. Keep the caller and the daemon pinned."""

from contextlib import closing
from functools import lru_cache
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from dispatch_store import digest, main_checkout, require


# ECMAScript trim() used by Paseo's create_agent schema. Preserve all internal whitespace.
JS_SPACE = '\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'


def validate(brief, body, profile):
    require(body.strip(JS_SPACE), '简报不能为空')
    if profile is not None:
        title = brief.stem.strip(JS_SPACE)
        require(
            title and len(title.encode('utf-16-le')) <= 120, '简报标题须为 1 至 60 个 UTF-16 单元，请缩短文件名'
        )
        require(profile.get('model') and profile.get('provider'), '人选缺少模型，暂停派单')


def cli(*args):
    return json.loads(subprocess.check_output(['paseo', *args, '--json'], timeout=30))


@lru_cache(maxsize=1)
def endpoint():
    require(not os.getenv('PASEO_AGENT_ID'), '站内派单需要原宿主的 MCP 调用身份，停止外部派单')
    require(not os.getenv('PASEO_HOST'), '仅支持本机已授权的 Paseo Home，远端请使用原宿主通道')
    status = cli('daemon', 'status')
    require(status.get('connectedDaemon') == 'reachable' and status.get('serverId'), '当前工作主机不可达')
    home = Path(os.environ.get('PASEO_HOME', '~/.paseo')).expanduser().resolve(strict=True)
    host, _, port = status['listen'].rpartition(':')
    require(host in ('127.0.0.1', 'localhost') and Path(status['home']).resolve() == home, '无法确认本机执行端')
    return status['serverId'], home, int(port)


def tool(name, **args):
    server, home, port = endpoint()
    require(args.get('serverId', server) == server, '当前主机与原派单不符')
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/event-stream',
        'MCP-Protocol-Version': '2025-06-18',
        'Authorization': 'Bearer ' + (home / 'local-credential').read_text().strip(),
    }
    data = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args))
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
    try:
        conn.request('POST', '/mcp/agents', json.dumps(data), headers)
        response = conn.getresponse()
        raw = response.read().decode()
        require(response.status == 200, f'{name} 请求未确认，HTTP {response.status}')
    except http.client.HTTPException as error:
        raise ValueError('工作主机回执不完整') from error
    finally:
        conn.close()
    frames = [line[5:] for line in raw.splitlines() if line.startswith('data:')]
    replies = [m for m in map(json.loads, frames or [raw]) if m.get('id') == 1]
    require(len(replies) == 1 and 'result' in replies[0], f'{name} 没有有效回执')
    result = replies[0]['result']
    require(not result.get('isError') and 'structuredContent' in result, f'{name} 未确认，核实原请求')
    out = result['structuredContent']
    require('serverId' not in args or out['serverId'] == server, '回执主机不一致')
    return out


def workers():
    server = endpoint()[0]
    require(tool('list_hosts')['self']['serverId'] == server, '人选来源与执行端不一致')
    result = tool('list_profiles')
    return [
        dict(p, serverId=server, usage=[result['usage'][key] for key in p.get('usageReportIds', [])])
        for p in result['profiles']
    ]


def workspace(server, cwd):
    data = tool('list_workspaces', serverId=server, cwd=cwd, includeBackground=True, limit=100)
    matches = [w for w in data['workspaces'] if w['cwd'] == cwd]
    require(not data.get('hasMore') and len(matches) == 1, f'需要唯一已登记的工作区，含后台工作区。请核实 {cwd}')
    result = tool('inspect_workspace', serverId=server, workspaceId=matches[0]['workspaceId'])
    require(all(result[k] == matches[0][k] for k in ('workspaceId', 'projectId', 'cwd')), '工作区归属发生变化')
    return {k: result[k] for k in ('serverId', 'projectId', 'workspaceId', 'cwd')}


def prepare(state, save, args, work):
    require(not args.session and not args.block, '当前平台不支持指定终端位置')
    server = endpoint()[0]
    require(state.setdefault('place', dict(serverId=server))['serverId'] == server, '不能切换执行端')
    main = main_checkout(work)
    target = workspace(server, work)
    if main != work:
        require(workspace(server, main)['projectId'] == target['projectId'], '工作树与主仓不在同一项目')
    return target


def assign(row, place, body, save, profile):
    server = place['serverId']
    if row.get('prior'):
        reply = tool(
            'send_agent_prompt', serverId=server, agentId=row['task'], prompt=body, activeTurnBehavior='queue'
        )
        require(reply.get('success'), '未确认续发，不再次发送')
        if reply.get('deliveryStatus') == 'queued' and reply.get('messageId'):
            row['queued'] = reply['messageId']
            save()
            return
        require(reply.get('disposition') == 'turn_started', '尚未确认新轮次，不再次发送')
        return
    settings = {
        k: profile[k] for k in ('modeId', 'thinkingOptionId', 'systemPrompt') if profile.get(k) is not None
    }
    if 'options' in profile:
        settings['features'] = profile['options']
    row.update(provider=profile['provider'], model=profile['model'], mode=profile.get('modeId'))
    save()
    reply = tool(
        'create_agent',
        serverId=server,
        workspaceId=row['target']['workspaceId'],
        provider=profile['provider'] + '/' + profile['model'],
        settings=settings,
        labels=row['labels'],
        title=Path(row['brief']).stem.strip(JS_SPACE),
        initialPrompt=body.strip(JS_SPACE),
    )
    row['task'] = reply['agentId']
    save()
    require(
        row['task']
        and reply['type'] == row['provider']
        and all(reply[k] == row['target'][k] for k in ('serverId', 'workspaceId', 'cwd'))
        and (not row['mode'] or reply.get('currentModeId') == row['mode']),
        '新任务回执不匹配，暂停处理',
    )


def history(row):
    log = cli('logs', row['task'])
    require(log['agentId'] == row['task'], '日志属于其他任务')
    return log['items']


def status(row, place, *, check_queue=True):
    server = place['serverId']
    target = row['target']
    if not row.get('task'):
        found = tool(
            'list_agents',
            serverId=server,
            workspaceId=target['workspaceId'],
            labels=row['labels'],
            includeBackground=True,
        )
        require(not found['hasMore'] and len(found['agents']) == 1, '未找到唯一的原任务，禁止重派')
        row['task'] = found['agents'][0]['agentId']
    observed = tool('get_agent_status', serverId=server, agentId=row['task'])
    snap = observed['snapshot']
    require(
        snap['id'] == row['task']
        and not snap.get('archivedAt')
        and all(snap[k] == target[k] for k in ('workspaceId', 'cwd'))
        and snap['provider'] == row['provider']
        and snap['model'] == row['model']
        and (not row['mode'] or snap['currentModeId'] == row['mode'])
        and snap['labels'].get('dispatch') == row['labels']['dispatch'],
        '任务人选、模型或执行位置不一致',
    )
    if snap.get('pendingPermissions'):
        return dict(status='待授权或答复')
    if observed['status'] != 'idle':
        return dict(status=observed['status'])
    if (
        snap.get('waitingOn')
        or snap.get('activeTurn')
        or snap.get('nextTurnPending')
        or (snap.get('backgroundWork') or {}).get('count')
    ):
        return dict(status='running')
    require(
        snap.get('attentionReason') in (None, 'finished') and not snap.get('lastError'),
        '本轮有待处理事项或异常，暂停收件',
    )
    if row.get('queued') and not row.get('round') and check_queue:
        last = next((item for item in reversed(history(row)) if item['type'] == 'user_message'), {})
        if last.get('messageId') == row['prior']:
            return dict(status='running', detail='输入已排队')
        require(row['queued'] in (last.get('messageId'), last.get('clientMessageId')), '排队输入与本轮不符')
    stamp = (snap.get('updatedAt'), snap.get('lastUserMessageAt'))
    return dict(status='done', stamp=stamp)


def transcript(items, body, prior, projected=False):
    inputs = [
        (i, x, x.get('messageId') or x.get('clientMessageId') or f'logs.items[{i}]')
        for i, x in enumerate(items)
        if x['type'] == 'user_message'
    ]
    require(
        inputs
        and inputs[-1][1]['text'] == body
        and (len(inputs) == 1 if not prior else len(inputs) >= 2 and inputs[-2][2] == prior),
        '原始输入或轮次不匹配',
    )
    i, _, key = inputs[-1]
    require(sum(id_ == key for _, _, id_ in inputs) == 1, '输入标识重复')
    turns = {x['turnId'] for x in items[i:] if x.get('turnId')}
    require(len(turns) <= 1, '本轮输入、回复与结束事件不属于同一回合')
    messages = []
    completed = False
    for item in items[i + 1 :]:
        kind = item['type']
        require(kind not in ('turn_canceled', 'turn_failed', 'error', 'interrupted'), '本轮中断，不能收件')
        if kind == 'turn_completed':
            require(not completed and not item.get('nextTurnPending'), '另有轮次待核实')
            completed = True
        if kind == 'assistant_message':
            require(not completed, '完成后又有回复，不能确定本轮原文')
            if not messages or item.get('messageId') != messages[-1].get('messageId'):
                messages = []
            messages.append(item)
    # Projected messages identify a candidate only. verified_report checks its terminal evidence.
    projected_end = (
        projected
        and items[i].get('messageId')
        and items[-1]['type'] == 'assistant_message'
        and items[-1].get('messageId')
    )
    require((completed or projected_end) and messages, '缺少最终回复或本轮结束事件')
    return key, ''.join(m['text'] for m in messages)


def report(row, place):
    """Read the last answer and its input. An answer can still be a partial reply."""
    before = status(row, place, check_queue=False)
    require(before['status'] == 'done', '任务尚未结束')
    target = row['target']
    ws = tool('inspect_workspace', serverId=place['serverId'], workspaceId=target['workspaceId'])
    require(all(ws[k] == v for k, v in target.items()), '工作区已变更')
    items = history(row)
    file = Path(row['brief']).read_bytes()
    require('digest' not in row or row['digest'] == digest(file), '简报与派发时不一致')
    body = file.decode()
    last = next((item for item in reversed(items) if item['type'] == 'user_message'), {})
    delivered = last.get('text')
    # create_agent trims the first prompt. A queued follow-up may preserve the
    # original prompt or expose the normalized provider input with the same queue ID.
    if not row.get('prior') or (row.get('queued') and delivered != body):
        body = body.strip(JS_SPACE)
    key, raw = transcript(items, body, row.get('prior'), projected=True)
    if row.get('queued'):
        require(row['queued'] in (key, last.get('clientMessageId')), '排队输入与本轮不符')
    require(not row.get('round') or row['round'] == key, '当前输入与原轮次不符')
    require(status(row, place, check_queue=False) == before, '取件期间任务状态变化')
    row['round'] = key
    fields = {k: v for k, v in target.items() if k != 'cwd'}
    fields['delivered_input'] = delivered
    for item in reversed(items):
        if item['type'] == 'user_message':
            break
        if item['type'] == 'turn_completed':
            fields['completion'] = dict(source='turn_completed', turn=item.get('turnId'))
        if item['type'] == 'assistant_message':
            fields.setdefault('message_id', item.get('messageId'))
    return raw, fields


def projected_completion(row, fields):
    """Paseo 0.21.6 stamps turnMetrics only for turn_completed. logs omits that row metadata."""
    db = endpoint()[1] / 'paseo.db'
    sql = """SELECT r.turn_id, r.row FROM timeline_rows r JOIN timeline_scopes s ON s.id=r.scope_id
             WHERE s.agent_id=? AND s.subagent_id IS NULL AND r.retired_by IS NULL
               AND r.seq_start>s.active_segment_start_seq AND r.item_type=?
             ORDER BY r.seq_start DESC LIMIT 1"""
    try:
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=1)) as connection:
            connection.execute('BEGIN')
            source, reply = [
                connection.execute(sql, (row['task'], kind)).fetchone()
                for kind in ('user_message', 'assistant_message')
            ]
    except sqlite3.Error as error:
        raise ValueError('无法核实本机回合结束记录，暂停收件') from error
    require(source and reply and source[0] and source[0] == reply[0], '缺少与本轮输入对应的回复')
    sent, answer = json.loads(source[1]), json.loads(reply[1])
    require(
        not sent.get('rejected')
        and not answer.get('rejected')
        and sent['item'].get('messageId') == row['round']
        and sent['item']['text'] == fields['delivered_input']
        and answer['item'].get('messageId') == fields['message_id']
        and answer.get('turnMetrics'),
        '缺少本轮成功结束的证据，保留现场',
    )
    return dict(source='turnMetrics', turn=source[0])


def verified_report(row, place):
    raw, fields = report(row, place)
    if 'completion' not in fields:
        fields['completion'] = projected_completion(row, fields)
    proof = dict(**fields['completion'], message=fields['message_id'], output=digest(raw.encode()))
    require(row.get('completion', proof) == proof, '执行记录与已收报告不一致')
    row['completion'] = proof
    return raw, fields


def finish(state, save):
    for row in {r['task']: r for r in state['tasks'].values()}.values():
        verified_report(row, state['place'])
