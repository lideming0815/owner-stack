"""Paseo transport contracts, separate from Rex window management."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'skills/setup-owner-stack/scripts'))
import dispatch_paseo as paseo


class Paseo(unittest.TestCase):
    def test_host_identity(self):
        with patch.dict(os.environ, PASEO_AGENT_ID='inside'), patch.object(paseo, 'cli') as cli:
            with self.assertRaisesRegex(ValueError, '身份'):
                paseo.workers()
            cli.assert_not_called()

    def test_final_text(self):
        history = [
            dict(type='user_message', text='review', messageId='i'),
            dict(type='assistant_message', text='checking', messageId='m'),
            dict(type='assistant_message', text='A ', messageId='n'),
            dict(type='assistant_message', text='B', messageId='n'),
            dict(type='turn_completed'),
        ]
        self.assertEqual(paseo.transcript(history, 'review', None), ('i', 'A B'))
        for bad in [
            history[:-1],
            history + history,
            history + [dict(type='turn_canceled')],
            history + [dict(type='user_message', text='next')],
        ]:
            with self.assertRaises(ValueError):
                paseo.transcript(bad, 'review', None)
        self.assertEqual(
            paseo.transcript(
                history + [dict(type='user_message', text='fix', messageId='i2'), *history[1:]], 'fix', 'i'
            ),
            ('i2', 'A B'),
        )

    def test_full_request_and_collect(self):
        profile = dict(
            id='r',
            provider='pi',
            model='lab/model',
            options={'fast': False},
            modeId='plan',
            systemPrompt='only review',
            thinkingOptionId='high',
        )
        place = dict(serverId='srv')
        dest = dict(serverId='srv', workspaceId='w', projectId='p', cwd='/work')
        row = dict(brief='review.md', cwd='/work', worker='r', target=dest, labels={'dispatch': 'unique'})
        snap = dict(
            id='agent', provider='pi', model='lab/model', labels=row['labels'], currentModeId='plan', **dest
        )
        calls = []

        def request(name, **args):
            calls.append((name, args))
            if name == 'create_agent':
                return dict(agentId='agent', type='pi', currentModeId='plan', **dest)
            if name == 'get_agent_status':
                return dict(serverId='srv', status='idle', snapshot=snap)
            if name == 'inspect_workspace':
                return dest
            self.fail(name)

        with (
            patch.object(paseo, 'tool', side_effect=request),
            patch.object(
                paseo,
                'cli',
                return_value={
                    'agentId': 'agent',
                    'items': [
                        dict(type='user_message', text='review', messageId='input'),
                        dict(type='assistant_message', text='raw'),
                        dict(type='turn_completed'),
                    ],
                },
            ),
        ):
            paseo.assign(row, place, 'review', lambda: None, profile)
            req = next(data for (op, data) in calls if op == 'create_agent')
            self.assertEqual(req['provider'], 'pi/lab/model')
            self.assertEqual(
                req['settings'],
                dict(modeId='plan', thinkingOptionId='high', features={'fast': False}, systemPrompt='only review'),
            )
            self.assertEqual(req['initialPrompt'], 'review')
            snap['backgroundWork'] = {'count': 1}
            self.assertEqual(paseo.status(row, place)['status'], 'running')
            snap.pop('backgroundWork')
            self.assertEqual(paseo.status(row, place)['status'], 'done')
            with patch.object(Path, 'read_bytes', return_value=b'review'):
                self.assertEqual(paseo.report(row, place)[0], 'raw')
            self.assertEqual(row['round'], 'input')
            snap['workspaceId'] = 'other'
            with self.assertRaises(ValueError):
                paseo.status(row, place)

    def test_queued_prompt_and_projected_log(self):
        dest = dict(serverId='s', projectId='p', workspaceId='w', cwd='/repo')
        row = dict(
            task='agent',
            prior='first',
            brief='fix.md',
            labels={'dispatch': 'unique'},
            target=dest,
            mode=None,
            provider='codex',
            model='m',
        )
        snap = dict(
            **dest,
            id='agent',
            provider='codex',
            model='m',
            labels=row['labels'],
            activeTurn=None,
            attentionReason='finished',
            status='idle',
            updatedAt='later',
            lastUserMessageAt='now',
        )
        place = dict(serverId='s')
        items = [
            dict(type='user_message', messageId='first', text='old'),
            dict(type='assistant_message', messageId='a', text='previous'),
        ]

        def request(method, **args):
            if method == 'send_agent_prompt':
                return dict(success=True, deliveryStatus='queued', messageId='second')
            if method == 'inspect_workspace':
                return dest
            return dict(status='idle', snapshot=snap)

        with (
            patch.object(paseo, 'tool', side_effect=request),
            patch.object(paseo, 'cli', return_value={'agentId': 'agent', 'items': items}),
            patch.object(Path, 'read_bytes', return_value=b'fix'),
        ):
            paseo.assign(row, place, 'fix', lambda: None, None)
            self.assertEqual(paseo.status(row, place)['status'], 'running')
            items.extend(
                [
                    dict(type='user_message', messageId='other', text='fix'),
                    dict(type='assistant_message', messageId='b', text='new'),
                ]
            )
            with self.assertRaises(ValueError):
                paseo.report(row, place)
            items[-2]['messageId'] = 'second'
            snap['attentionReason'] = 'error'
            with self.assertRaises(ValueError):
                paseo.report(row, place)
            snap['attentionReason'] = 'finished'
            self.assertEqual(paseo.report(row, place)[0], 'new')
            self.assertEqual(row['round'], 'second')


if __name__ == '__main__':
    unittest.main()
