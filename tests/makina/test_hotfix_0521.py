"""Recreate the QQ report with synthetic scores and the installed adapter, without a network."""
import asyncio
import json
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nonebot.exception import FinishedException
from PIL import Image
import test_r2c_delivery as transport
from test_r2c_transport_audit import _OfficialBot, _event, _onebot, Message
from taiko_bot.makina import service
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.runtime import center_markdown_media as cache
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers

LEAK = re.compile(r'~[0-9a-f]{16}|#[0-9a-f]{12}', re.I)
FACTS = ('新成就 · 第一枚金合格', '回忆解锁 · 约好的，做到了、第一枚金合格', '太鼓履历有新的永久里程碑，已经为你记下了。')


def sample(case):
    case.ask()
    case.w.practice(10, high_score=945000)
    project = service.project

    def reported(command, state, catalog):
        # Supply only the three reported unlocks at the projection boundary.
        values = dict(state, added=['gold_pass_1'], new_memories=['goal', 'gold'], new_personal=0,
                      legacy=dict(state['legacy'], new_milestones=1, adopted=False))
        return project(command, values, catalog)

    with patch.object(service, 'project', reported):
        return case.ask()


async def packet(w, reply, kind, directory, fail=''):
    captured, drawn = [], []
    original = Canvas.render

    def paint(canvas, *args, **kwargs):
        drawn.extend(canvas.strings)
        return original(canvas, *args, **kwargs)

    one = kind == 'onebot'
    from qq_roundtrip import WireBot
    bot = WireBot()
    event = _onebot(w, 'makina') if one else _event(kind)

    async def send(message):
        await bot.send(event, message)

    async def finish(message=None, **kwargs):
        if one:
            captured.append(Message(message))
        raise FinishedException

    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root, patch.multiple(
            cache, QQ_MARKDOWN_IMAGE_CACHE_DIR=Path(root), QQ_MARKDOWN_IMAGE_BASE_URL='https://example.invalid'), \
            patch.object(Canvas, 'render', paint), patch.object(
                makina, '_picture', side_effect=OSError if fail == 'render' else None, wraps=makina._picture), \
            patch.object(cache, 'write_public_image', side_effect=OSError if fail == 'cache' else None,
                         wraps=cache.write_public_image):
        result = await makina.send_verified(helpers, SimpleNamespace(send=send, finish=finish), event,
            reply.text, lambda: None, controls=reply.controls, image=True, reply=reply)
        if one:
            message, = captured
            body = dict(text=message.extract_plain_text(), images=len(message['image']))
        else:
            (_, _, data), = bot.sent
            assert result.reference or not data['keyboard']
            markdown = data['markdown'].content
            body = dict(markdown=markdown, keyboard=json.loads(data['keyboard'].model_dump_json(exclude_none=True)))
            if result == 'image':
                path, = Path(root).glob('*.png')
                with Image.open(path) as im:
                    assert f'img#{im.width}px #{im.height}px' in markdown
                    body['size'] = im.size
                if directory:
                    (directory / f'{kind}.png').write_bytes(path.read_bytes())
        body['format'] = result
        if directory:
            (directory / f'{kind}-{fail or result}.json').write_text(json.dumps(body, ensure_ascii=False, indent=2))
        return body, ''.join(drawn)


class ClientReport(unittest.TestCase):
    setUp = transport.Transport.setUp
    deliver = transport.Transport.deliver
    ask = transport.Transport.ask

    def test_cache_and_wire(self):
        reply = sample(self)
        for kind in ('group', 'c2c', 'onebot'):
            with self.subTest(kind=kind):
                body, ink = asyncio.run(packet(self.w, reply, kind, None))
                self.assertEqual(body['format'], 'image')
                self.assertNotRegex(str(body) + ink, LEAK)
                for fact in FACTS:
                    self.assertEqual(ink.count(fact), 1)
                    self.assertEqual(reply.text.count(fact), 1)
                self.assertIn('本次收获', ink)
                if kind == 'onebot':
                    self.assertEqual(body['images'], 1)
                    self.assertNotIn('新成就', body['text'])
                else:
                    self.assertRegex(body['markdown'], r'^!\[img#\d+px #\d+px\]\(https://[^)]+\)$')
                    keys = {b['render_data']['label']: b['action'] for r in body['keyboard']['content']['rows']
                            for b in r['buttons']}
                    for word, command in (('羁绊故事', '羁绊故事'), ('更多玩法', '更多'), ('回忆相册', '回忆相册'),
                                          ('更新并结算', '更新并结算')):
                        self.assertEqual(keys[word]['data'], 'makina ' + command)
                        self.assertTrue(keys[word]['enter'])

    def test_before_first_send(self):
        reply = sample(self)
        for failure in ('cache', 'render'):
            body, _ = asyncio.run(packet(self.w, reply, 'group', None, failure))
            self.assertEqual(body['format'], 'text')
            self.assertNotRegex(str(body), LEAK)
            for fact in FACTS:
                self.assertEqual(body['markdown'].count(fact), 1)

    rows = transport.Transport.rows

    def test_navigation_cannot_settle_a_new_score(self):
        from test_r2c_transport_audit import _registered, _controls

        from taiko_bot.makina.release_calendar import ANCHOR
        w, qq = self.w, _OfficialBot()
        w.now = ANCHOR + 600
        w.publish(w.now - 5)
        w.fx.state.records.append((2, 'qq_official:bound', *w.fx.state.records[0][2:]))
        with _registered(w) as dispatch:
            def send(command, key):
                asyncio.run(dispatch(qq, _event('group', text=command, key=key)))
                return qq.sent[-1][2]

            home = send('makina', 'open')
            menu = send(dict(_controls(home))['羁绊故事'], 'bond')
            command = dict(_controls(menu))['羁绊进度']
            self.assertEqual(command, 'makina 羁绊')
            self.assertIn('![img#', send(command, 'first')['markdown'].content)
            lookup = 'SELECT COUNT(*) FROM practice_event'
            before = self.rows(lookup)
            paid = self.rows('SELECT * FROM reward')
            w.practice(10, high_score=945000)
            for key in ('second', 'second', 'third'):
                prompt = send(command, key)['markdown'].content
                self.assertIn('更新进度', prompt)
                keys = dict(_controls(qq.sent[-1][2]))
                self.assertEqual(keys['返回原页'], command)
                self.assertNotRegex(prompt, LEAK)
            self.assertEqual(len(qq.sent), 5)
            self.assertEqual(self.rows(lookup), before)
            self.assertEqual(self.rows('SELECT * FROM reward'), paid)
            self.assertIn('![img#', send(keys['更新进度'], 'update')['markdown'].content)
            self.assertGreater(self.rows(lookup), before)
            credited = self.rows('SELECT * FROM reward')
            self.assertNotEqual(credited, paid)
            self.assertIn('![img#', send(command, 'fourth')['markdown'].content)
            self.assertEqual(self.rows('SELECT * FROM reward'), credited)

    def test_invalid_legacy_tokens_never_become_typed_actions(self):
        from test_r2c_transport_audit import _registered
        w, qq = self.w, _OfficialBot()
        w.fx.state.records.append((2, 'qq_official:bound', *w.fx.state.records[0][2:]))
        with _registered(w) as dispatch:
            commands = ('makina 确认分享 #123', 'makina 确认清空 ~invalid', 'makina 羁绊 ~0123456789abcdef')
            for index, command in enumerate(commands, 1):
                asyncio.run(dispatch(qq, _event('group', text=command, key=str(index))))
                self.assertEqual(len(qq.sent), index)
                packet = qq.sent[-1][2]
                self.assertIn('失效', packet['markdown'].content)
                self.assertNotIn(command.split()[-1], str(packet))
                self.assertNotIn('![img#', packet['markdown'].content)
