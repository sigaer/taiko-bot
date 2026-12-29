"""Bounded synthetic taiko2025 dispatch/cache regression; no real accounts or APIs.

Run with an installed center/client interpreter, optionally --source for development.
"""
import argparse
import asyncio
import base64
from contextlib import nullcontext
from dataclasses import replace
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

parser = argparse.ArgumentParser()
parser.add_argument('--source', type=Path)
parser.add_argument('--enable-annual-2026', action='store_true')
parser.add_argument('--profile', choices=('center', 'client'), default='center')
parser.add_argument('--template', type=Path, help='Optional staged public summary template; never player images')
args = parser.parse_args()
if args.enable_annual_2026:
    os.environ['TAIKO_2026_ENABLED'] = '1'
else:
    os.environ.pop('TAIKO_2026_ENABLED', None)
if args.source:
    sys.path.insert(0, str(args.source))
workspace = tempfile.TemporaryDirectory(prefix='summary-official-', dir=os.getenv('QA_RUN_TMPDIR'))
root = Path(workspace.name)
(root / 'songs').mkdir()
(root / 'songs/song_data.json').write_text('[]')
os.environ.update(
    TAIKO_BOT_ROOT=str(root), TAIKO_RUNTIME_ROOT=str(root), TAIKO_CENTER_ROOT=str(root),
    TAIKO_USERDATA_DIR=str(root / 'userdata'), TAIKO_RUNTIME_ENV_FILE=str(root / 'absent.env'),
    TAIKO_DB_USER='synthetic', TAIKO_DB_PASSWORD='synthetic', TAIKO_DB_NAME='offline_test',
    QQ_MARKDOWN_IMAGE_CACHE_DIR=str(root / 'qq-images'),
    QQ_MARKDOWN_IMAGE_BASE_URL='https://fixture.invalid/images',
)


def guard(event, values):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Network forbidden')
    if event == 'open' and isinstance(values[0], (str, bytes)):
        path = os.fsdecode(values[0])
        if path.startswith(('/home/sigaer/taiko/', '/home/sigaer/git/', '/etc/taiko')):
            raise AssertionError('Production data forbidden')
    if event == 'sqlite3.connect' and not Path(values[0]).resolve().is_relative_to(root):
        raise AssertionError('Nonfixture SQL forbidden')


sys.addaudithook(guard)
import nonebot
from PIL import Image
from nonebot.adapters.onebot.v11 import Adapter, Bot, Message, GroupMessageEvent
from nonebot.adapters.qq import Adapter as QQAdapter, Bot as QQBot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import GroupAtMessageCreateEvent, C2CMessageCreateEvent
from nonebot.matcher import matchers
from nonebot.message import handle_event, run_postprocessor
from taiko_application.private_input import AuthorizedTarget

nonebot.init(driver='~fastapi+~httpx', log_level='CRITICAL',
             taiko_song_profile=args.profile, taiko_song_public_root=str(root))
entry = nonebot.require('taiko_bot.runtime.player.entry')
nonebot.require('taiko_bot.runtime.community.community_entry')
from importlib import import_module
query = entry.query_cluster
host = import_module(f'taiko_bot.runtime.player.{args.profile}.summary_host')
compat = import_module(f'taiko_bot.runtime.community.{args.profile}.compat')
all_matchers = {priority: list(items) for priority, items in matchers.items()}
features = import_module('feature_handler.feature_handler')
features.is_feature_enabled = lambda *a, **kw: True
features.is_group_allowed = lambda *a, **kw: True
import pymysql
pymysql.connect = Mock(side_effect=AssertionError('Real SQL forbidden'))
nonebot.get_driver().register_adapter(Adapter)
nonebot.get_driver().register_adapter(QQAdapter)
onebot = Bot(nonebot.get_adapter(Adapter), '90000')
qq = QQBot(nonebot.get_adapter(QQAdapter), '90000', BotInfo(id='90000', token='fixture', secret='fixture'))
errors = []


@run_postprocessor
async def record_error(exception: Exception | None):
    if exception:
        errors.append(exception)


def png(color='blue'):
    stream = BytesIO()
    Image.new('RGB', (499, 5194), color).save(stream, 'PNG')
    return stream.getvalue()


def large_png():
    if args.template:
        return args.template.read_bytes()
    import random
    # High byte size at the real report dimensions, rather than a highly
    # compressible solid-color stand-in. All channels contain synthetic data.
    raw = random.Random(2025).randbytes(499 * 5194 * 4)
    raw = raw.translate(bytes(192 + value // 4 for value in range(256)))
    stream = BytesIO()
    Image.frombytes('RGBA', (499, 5194), raw).save(stream, format='PNG')
    return stream.getvalue()


def event_for(platform, text):
    if platform == 'onebot':
        message = Message(text)
        return GroupMessageEvent(time=1, self_id=90000, post_type='message', message_type='group',
            sub_type='normal', message_id=1, user_id=12345, group_id=123, message=message,
            original_message=message, raw_message=text, font=0, sender={'user_id':12345}, to_me=True)
    common = dict(id='fixture-event', content=text, timestamp='2026-12-04T00:00:00+00:00', to_me=True)
    if platform == 'qq-private':
        return C2CMessageCreateEvent(**common, author={'id':'fixture-user', 'user_openid':'fixture-user'})
    return GroupAtMessageCreateEvent(**common,
        author={'id':'fixture-user', 'member_openid':'fixture-user', 'bot':False, 'member_role':'member'},
        group_id='fixture-group', group_openid='fixture-group')


class Provider:
    summary_utime = '2026-12-04 12:00:00'
    denied = False

    def prepare(self, actor, principal, **kwargs):
        self.selection = actor, principal, kwargs
        if getattr(self, 'unbound', False):
            raise entry.TinfoDenied(404)
        target = AuthorizedTarget(actor, principal, '111', ('111',), '111', 'binding-v1')
        self.private = SimpleNamespace(authorized_target=target, current={'songs':[]}, current_failure=None)
        return self.private

    def verify(self, private):
        if self.denied:
            raise entry.TinfoDenied()


class SummaryTests(unittest.TestCase):
    def setUp(self):
        for priority in list(matchers):
            matchers[priority] = []
        for matcher in (query.summary, compat.qq_official_unsupported_gate):
            matchers[matcher.priority].append(matcher)
        errors.clear()
        self.provider = Provider()
        self.image = png()
        self.render = Mock(return_value=self.image)
        self.send = AsyncMock(return_value={'message_id':'fixture-reply'})
        self.proactive = AsyncMock(return_value=True)
        self.patches = [
            patch.object(entry, 'create_provider', return_value=self.provider),
            patch.object(query, 'render_summary', self.render),
            patch.object(onebot, 'send', self.send), patch.object(qq, 'send', self.send),
            patch.object(entry.helpers, '_should_attach_quick_actions_to_text', return_value=False),
            patch.object(entry.helpers, 'send_image_reply', wraps=entry.helpers.send_image_reply),
            patch.object(entry.helpers, 'send_text_reply', wraps=entry.helpers.send_text_reply),
            patch('taiko_bot.runtime.player.query_access.ensure_assets', new=AsyncMock(return_value=True)),
        ]
        if args.profile == 'center':
            self.patches.append(patch.object(entry.helpers, '_taiko_bind_usage_markdown_message', return_value='请先绑定账号'))
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def dispatch(self, platform='qq', text='taiko2025'):
        asyncio.run(handle_event(onebot if platform == 'onebot' else qq, event_for(platform, text)))
        self.assertEqual(errors, [])
        self.assertEqual(self.send.await_count, 1)
        return self.send.call_args.kwargs['message']

    def test_group_private_and_onebot_reach_original_summary(self):
        for platform in ('qq', 'qq-private', 'onebot'):
            for command in ('taiko2025', '/taiko2025', '/TAIKO2025 '):
                with self.subTest(platform=platform, command=command):
                    self.send.reset_mock()
                    self.render.reset_mock()
                    message = self.dispatch(platform, command)
                    self.render.assert_called_once_with(self.provider, self.provider.private)
                    actor, principal, options = self.provider.selection
                    self.assertEqual(actor, principal)
                    self.assertTrue(actor.startswith('onebot_v11:' if platform == 'onebot' else 'qq_official:'))
                    self.assertEqual(options, {'summary_command':True} if args.profile == 'center' else {})
                    self.assertEqual([part.type for part in ([message] if platform == 'onebot' else message)], ['image'] if platform == 'onebot' else ['markdown'])
                    if platform != 'onebot':
                        url = message[0].data['markdown'].content
                        self.assertIn('499px #5194px', url)
                        self.assertEqual(next((root / 'qq-images').glob('*.png')).read_bytes(), self.image)

    def test_unbound_shows_binding_hint(self):
        self.provider.unbound = True
        message = self.dispatch()
        self.assertIn('请先绑定账号', str(message))
        self.render.assert_not_called()

    def test_large_summary_uses_bounded_jpeg_for_qq_and_preserves_onebot_png(self):
        from taiko_bot.runtime.player.summary_delivery import MAX_SUMMARY_DELIVERY_BYTES
        original = large_png()
        self.assertGreater(len(original), 5_000_000)
        self.render.return_value = original
        for platform in ('qq', 'qq-private', 'onebot'):
            with self.subTest(platform=platform):
                self.send.reset_mock()
                message = self.dispatch(platform)
                if platform == 'onebot':
                    self.assertEqual(base64.b64decode(message.data['file'][9:]), original)
                else:
                    url = message[0].data['markdown'].content
                    self.assertIn('.jpg', url)
                    image_name = url.split('/')[-1].rstrip(')')
                    payload = (root / 'qq-images' / image_name).read_bytes()
                    self.assertLessEqual(len(payload), MAX_SUMMARY_DELIVERY_BYTES)
                    with Image.open(BytesIO(payload)) as decoded:
                        decoded.load()
                        self.assertEqual((decoded.format, decoded.mode, decoded.size), ('JPEG', 'RGB', (499, 5194)))
                self.assertEqual(self.render.return_value, original)

    def test_oversized_transparent_image_gets_white_matte(self):
        from taiko_bot.runtime.player.summary_delivery import prepare_summary_image
        with Image.open(BytesIO(large_png())) as source:
            image = source.convert('RGBA')
            image.putalpha(0)
            stream = BytesIO()
            image.save(stream, format='PNG')
        raw = stream.getvalue()
        self.assertGreater(len(raw), 2 * 1024 * 1024)
        prepared = prepare_summary_image(raw, official=True)
        with Image.open(BytesIO(prepared)) as decoded:
            self.assertEqual(decoded.getpixel((249, 1000)), (255, 255, 255))

    def test_budget_failure_is_reported_before_publishing_image(self):
        from taiko_bot.runtime.player import summary_delivery
        self.render.return_value = large_png()
        before = {path.name for path in (root / 'qq-images').glob('*')}
        with patch.object(summary_delivery, 'MAX_SUMMARY_DELIVERY_BYTES', 1):
            self.assertIn('查不到捏', str(self.dispatch()))
        self.assertEqual({path.name for path in (root / 'qq-images').glob('*')}, before)

    def test_production_router_selects_summary_and_preserves_feature_switch(self):
        if args.profile != 'center':
            self.skipTest('Command router is center-only')
        from sakura_command_routing.registry import collect
        from sakura_command_routing.policy import choose
        rows = collect('taiko', all_matchers)
        for text in ('taiko2025', '/TAIKO2025'):
            for context in ('group', 'private'):
                selected = choose(text, rows, {'taiko'}, 'qq', context)
                self.assertEqual(selected.targets, (('taiko', query.summary._sakura_route_id),))
        disabled = choose('taiko2025', rows, {'taiko'}, 'qq', feature_flags={'taiko':False})
        self.assertNotIn(('taiko', query.summary._sakura_route_id), disabled.targets)

    @unittest.skipUnless(args.profile == 'center', 'Center-only annual report')
    def test_2026_route_first_issue_reuse_and_authorization(self):
        from sakura_command_routing.registry import collect
        from sakura_command_routing.policy import choose
        rows = collect('taiko', all_matchers)
        if not args.enable_annual_2026:
            self.assertFalse(hasattr(query, 'boarding_pass'))
            for platform in ('qq', 'onebot'):
                for context in ('group', 'private'):
                    for text in ('taiko2026', '/TAIKO2026', 'taiko2026 u0', '/taiko2026 U1'):
                        self.assertFalse(choose(text, rows, {'taiko'}, platform, context).targets)
            return
        route = query.boarding_pass
        matchers[route.priority].append(route)
        with patch.dict(os.environ, STATE_DIRECTORY=str(root / "annual")), \
                patch.object(query.annual2026, "generate", return_value=self.image) as generate:
            for platform, command in [('qq', 'taiko2026'), ('qq-private', '/TAIKO2026'), ('onebot', 'taiko2026 u1')]:
                context = 'private' if platform == 'qq-private' else 'group'
                selected = choose(command, rows, {'taiko'}, 'qq' if platform.startswith('qq') else 'onebot', context)
                self.assertEqual(selected.targets, (('taiko', route._sakura_route_id),))
                self.send.reset_mock()
                self.dispatch(platform, command)
                self.assertEqual(entry.helpers.send_image_reply.call_args.args[2], self.image)
            self.assertEqual(generate.call_count, 1)
            self.assertEqual(generate.call_args.args[2], 1)
            self.render.assert_not_called()
            self.provider.denied = True
            self.send.reset_mock()
            self.dispatch('onebot', 'taiko2026')
            self.assertEqual(entry.helpers.send_image_reply.await_count, 3)
            self.assertEqual(generate.call_count, 1)

    @unittest.skipUnless(args.profile == 'center' and args.enable_annual_2026, 'Requires taiko2026')
    def test_2026_rejects_explicit_and_default_merged_before_read_or_issue(self):
        from taiko_bot.runtime.player.center import tinfo_provider
        from taiko_bot.runtime.player.center.bot_binding_mutation import _Row

        route = query.boarding_pass
        matchers[route.priority].append(route)
        provider = tinfo_provider.TinfoHostProvider(connection_factory=None, userdata_root=root / 'userdata')

        def selection(_, actor):
            rows = [_Row(i, actor, str(i), i, int(i == 1), 'wahlap', 1) for i in (1, 2)]
            return rows, default_merged, 'fixture'

        with patch.object(entry, 'create_provider', return_value=provider), \
                patch.object(tinfo_provider, 'read_selection', side_effect=selection), \
                patch.object(tinfo_provider, 'materialize_merged_bind_userdata') as merge, \
                patch.object(provider, '_store') as store, \
                patch.object(query.annual2026.store, 'get_or_issue', return_value=self.image) as issue:
            for platform, command, default_merged in (
                ('qq', 'taiko2026 u0', False), ('qq-private', '/TAIKO2026 U0', False),
                ('onebot', 'taiko2026', True),
            ):
                self.send.reset_mock()
                message = str(self.dispatch(platform, command))
                self.assertIn('不支持 u0', message)
                self.assertIn('taiko2026 u1', message)
            merge.assert_not_called()
            store.assert_not_called()
            issue.assert_not_called()
            entry.helpers.send_image_reply.assert_not_awaited()

            # An explicit real slot overrides the merged default for this request only.
            view = store.return_value.reader.return_value
            view.publication = {'id': 'fixture'}
            view.current_only = None
            view.decoded.return_value = {'songs': []}
            for slot in ('1', '2'):
                self.send.reset_mock()
                self.dispatch('onebot', 'taiko2026 u' + slot)
                self.assertEqual(issue.call_args.args[0].members, (slot,))
            self.assertEqual(issue.call_count, 2)
            merge.assert_not_called()

    def test_old_or_missing_current_shows_update_hint(self):
        if args.profile == 'client':
            self.skipTest('Client captures request time rather than native file time')
        for updated in ('2025-12-31 23:59:59', '2026-01-02 23:59:59', 'invalid', None):
            with self.subTest(updated=updated):
                self.send.reset_mock()
                self.provider.summary_utime = updated
                self.assertIn('请更新数据后使用', str(self.dispatch()))
                self.render.assert_not_called()

    def test_render_failure_uses_official_transport(self):
        self.render.side_effect = ValueError('synthetic missing data')
        self.assertIn('查不到捏', str(self.dispatch()))

    def test_binding_change_before_publication_does_not_send_image(self):
        before = {path.name: path.read_bytes() for path in (root / 'qq-images').glob('*')}
        def changed(*unused):
            self.provider.denied = True
            return self.image
        self.render.side_effect = changed
        self.assertIn('可能不给看', str(self.dispatch()))
        self.assertEqual({path.name: path.read_bytes() for path in (root / 'qq-images').glob('*')}, before)
        entry.helpers.send_image_reply.assert_called_once()
        self.assertNotIn('markdown', [part.type for part in self.send.call_args.kwargs['message']])

    def test_passive_limit_uses_existing_fallback(self):
        if args.profile != 'center':
            self.skipTest('Proactive fallback is center-only')
        self.send.side_effect = RuntimeError('40034128')
        module = import_module(f'taiko_bot.runtime.player.{args.profile}.messages')
        with patch.object(module, '_send_qq_proactive', self.proactive):
            asyncio.run(handle_event(qq, event_for('qq', 'taiko2025')))
        self.assertEqual(errors, [])
        self.proactive.assert_awaited_once()
        self.assertEqual([part.type for part in self.proactive.call_args.args[2]], ['markdown'])

    def test_binding_change_after_failed_send_blocks_fallback(self):
        if args.profile != 'center':
            self.skipTest('Proactive fallback is center-only')
        async def send(*unused, **kwargs):
            if self.send.await_count == 1:
                self.provider.denied = True
                raise RuntimeError('40034128')
            return {'message_id':'denied-hint'}
        self.send.side_effect = send
        module = import_module(f'taiko_bot.runtime.player.{args.profile}.messages')
        with patch.object(module, '_send_qq_proactive', self.proactive):
            asyncio.run(handle_event(qq, event_for('qq', 'taiko2025')))
        self.assertEqual(errors, [])
        self.assertEqual(self.send.await_count, 2)
        self.proactive.assert_not_awaited()
        self.assertIn('可能不给看', str(self.send.call_args.kwargs['message']))

    def test_transport_failure_does_not_retry_arbitrarily(self):
        self.send.side_effect = RuntimeError('synthetic delivery failure')
        module = import_module(f'taiko_bot.runtime.player.{args.profile}.messages')
        with patch.object(module, '_send_qq_proactive', self.proactive) if args.profile == 'center' else nullcontext():
            asyncio.run(handle_event(qq, event_for('qq', 'taiko2025')))
        self.assertEqual(len(errors), 1)
        self.assertIn('synthetic delivery failure', str(errors[0]))
        self.assertEqual(self.send.await_count, 1)
        self.proactive.assert_not_awaited()

    def test_cache_reuse_and_merged_binding_invalidation(self):
        self.provider.prepare('qq_official:fixture', 'qq_official:fixture')
        private = self.provider.private
        private.authorized_target = replace(private.authorized_target, user_id='u0_qq_official_fixture', members=('111','222'))
        cache_root = root / 'cache-test'
        with patch.object(host, 'root', return_value=cache_root), \
             patch.object(host.summary_render, 'render_taiko_2025_summary', return_value=self.image) as render, \
             patch.object(host.summary_render, 'load_song_db', return_value={}), \
             patch.object(host.summary_render, 'find_twso_record', side_effect=AssertionError('Merged IDs have no TWSO rank')), \
             patch(f'taiko_bot.runtime.player.{args.profile}.b30_support.score_calculator.compute_all_from_userdata_records', return_value=[]):
            self.assertEqual(host.render_summary(self.provider, private), self.image)
            cached = next((cache_root / 'output').glob('*.png'))
            modified = cached.stat().st_mtime_ns
            self.assertEqual(host.render_summary(self.provider, private), self.image)
            self.assertEqual(cached.stat().st_mtime_ns, modified)
            self.assertEqual(render.call_count, 1)
            private.authorized_target = replace(private.authorized_target, members=('111','333'), binding_observation='binding-v2')
            host.render_summary(self.provider, private)
            self.assertEqual(render.call_count, 2)
            self.assertIsNone(render.call_args.kwargs['twso_rec'])
            self.provider.denied = True
            with self.assertRaises(entry.TinfoDenied):
                host.render_summary(self.provider, private)


if __name__ == '__main__':
    try:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    finally:
        workspace.cleanup()
