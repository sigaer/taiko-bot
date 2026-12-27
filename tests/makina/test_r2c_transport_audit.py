"""Offline probes across the native service, QQ adapter dispatch and receipt transactions."""
import asyncio
from contextlib import contextmanager
from functools import partial
import json
import os
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
from nonebot.adapters.qq import Bot as QQBot
from nonebot.adapters.qq.event import (
    AtMessageCreateEvent, C2CMessageCreateEvent, GroupAtMessageCreateEvent, GroupMessageCreateEvent, MessageCreateEvent,
)
from nonebot.adapters.qq.exception import ActionFailed, NetworkError
from nonebot.drivers import Response
from nonebot.exception import FinishedException
from nonebot.rule import Rule

import test_r2c_delivery as transport
from qq_roundtrip import WireBot, event as dispatch_event
from test_qq_route import InProcessBot
import test_r2c_redelivery as redelivery
from taiko_bot.makina import service, visits
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers, messages


def _rejection(code=40034128, message='synthetic passive limit'):
    return ActionFailed(Response(400, content=json.dumps(dict(code=code, message=message)).encode()))


def _event(kind, *, openid='bound', user='bound', group='room', text='makina', key='inbound'):
    if hasattr(text, 'reference'):
        return dispatch_event(kind, text, key, openid, group)
    common = dict(id=key, content=text, timestamp='2027-01-11T08:00:00+08:00')
    if kind in ('channel', 'plain-channel'):
        event = AtMessageCreateEvent if kind == 'channel' else MessageCreateEvent
        return event(**common, guild_id='guild', channel_id='channel', author=dict(id=user))
    if kind in ('group', 'plain-group'):
        event = GroupAtMessageCreateEvent if kind == 'group' else GroupMessageCreateEvent
        return event(**common, group_id='local', group_openid=group,
                     author=dict(id=user, member_openid=openid, bot=False, member_role='member'))
    return C2CMessageCreateEvent(**common, author=dict(id=user, user_openid=openid))


class _Transport:
    """Use the actual installed adapter's destination selection. All endpoints below are in memory."""
    def __init__(self, event, rejection):
        self.event, self.rejection = event, rejection
        self.passive, self.proactive = [], []

    async def send(self, message):
        return await QQBot.send(self, self.event, message)

    async def finish(self):
        raise FinishedException

    async def send_to_channel(self, channel_id, **kwargs):
        self._record('channel', channel_id, **kwargs)

    async def send_to_group(self, group_openid, **kwargs):
        self._record('group', group_openid, **kwargs)

    async def send_to_c2c(self, openid, **kwargs):
        self._record('c2c', openid, **kwargs)

    def _record(self, kind, address, *, message, msg_id=None, **kwargs):
        assert message
        if msg_id:
            self.passive.append((kind, address))
            raise self.rejection
        self.proactive.append((kind, address))

    def run(self):
        return asyncio.run(makina.send_verified(helpers, self, self.event, '合成回信', lambda: None))


class OfficialFallback(unittest.TestCase):
    def test_known_structured_rejection_stays_in_the_same_conversation(self):
        for kind, address in (('group', 'room'), ('c2c', 'bound')):
            with self.subTest(kind=kind):
                api = _Transport(_event(kind), _rejection())
                self.assertEqual(api.run(), 'text')
                self.assertEqual(api.passive, [(kind, address)])
                self.assertEqual(api.proactive, api.passive)

    def test_error_code_is_not_inferred_from_a_request_id_or_a_different_error(self):
        for error in (NetworkError('timeout trace=1400341282'), TimeoutError('trace=40034128'),
                      _rejection(40001, 'request=40034128')):
            with self.subTest(error=error):
                api = _Transport(_event('group'), error)
                with self.assertRaises(makina.DeliveryFailed):
                    api.run()
                self.assertEqual(api.passive, [('group', 'room')])
                self.assertFalse(api.proactive)

    def test_channel_rejection_cannot_change_the_destination_to_private_chat(self):
        api = _Transport(_event('channel'), _rejection())
        with self.assertRaises(makina.DeliveryFailed):
            api.run()
        self.assertEqual(api.passive, [('channel', 'channel')])
        self.assertFalse(api.proactive)

    def test_inconsistent_c2c_ids_never_send_to_the_unverified_id(self):
        event = _event('c2c', user='opaque', openid='bound')
        self.assertEqual(helpers.get_identity_key(event=event), 'qq_official:bound')
        api = _Transport(event, _rejection())
        with self.assertRaises(makina.DeliveryFailed):
            api.run()
        self.assertFalse(api.passive or api.proactive)

    def test_missing_group_or_user_openid_never_triggers_proactive_delivery(self):
        private, group = _event('c2c'), _event('group')
        del private.author.user_openid
        del group.group_openid
        for event in (private, group, _event('c2c', openid=''), _event('group', group='')):
            with self.subTest(kind=type(event).__name__):
                api = _Transport(event, _rejection())
                with self.assertRaises(makina.DeliveryFailed):
                    api.run()
                self.assertFalse(api.passive or api.proactive)


class _OfficialBot(QQBot):
    """Keep QQBot.send and send_to_* real. Only replace the HTTP endpoints."""
    def __init__(self, *, revoke_on_upload=None):
        super().__init__(SimpleNamespace(get_name=lambda: 'QQ'), '2', None)
        self.sent, self.uploads = [], []
        self.revoke_on_upload = revoke_on_upload

    async def post_group_messages(self, group_openid, **data):
        self.sent.append(('group', group_openid, data))

    async def post_c2c_messages(self, openid, **data):
        self.sent.append(('c2c', openid, data))

    async def post_group_files(self, group_openid, **data):
        return self._upload(group_openid, data)

    async def post_c2c_files(self, openid, **data):
        return self._upload(openid, data)

    def _upload(self, address, data):
        self.uploads.append((address, data['srv_send_msg']))
        if self.revoke_on_upload:
            self.revoke_on_upload()
        return SimpleNamespace(file_info='synthetic-file')

    async def call_api(self, *args, **kwargs):
        raise AssertionError('Unexpected external adapter call')


def _controls(packet):
    if 'actions' in packet:
        return packet['actions']
    return [(item.render_data.label, item.action.data)
            for row in packet['keyboard'].content.rows for item in row.buttons]


def _onebot(w, text, *, key=7):
    return PrivateMessageEvent(time=w.now, self_id=1, post_type='message', user_id=100000,
                               message_type='private', sub_type='friend', message=Message(text),
                               message_id=key, raw_message=text, font=0, sender=dict(user_id=100000))


@contextmanager
def _registered(w):
    host = SimpleNamespace(helpers=helpers, create_provider=lambda: w.fx.provider, feature_on=lambda _: Rule())
    matcher = makina.install(host)
    env = dict(TAIKO_CENTER_ROOT=str(w.fx.root), TAIKO_USERDATA_DIR=str(w.fx.userdata),
               TAIKO_R21_STATE=str(w.fx.batches), TAIKO_MAKINA_STATE=str(w.path.parent))

    async def dispatch(bot, event):
        state = {}
        assert await matcher.rule(bot, event, state)
        await matcher().run(bot, event, state)

    try:
        with patch.dict(os.environ, env), patch.object(
                makina, 'handle_text', partial(service.handle_text, clock=lambda: w.now)), patch.object(
                messages, 'cache_markdown_image_url', return_value='https://example.invalid/offline'):
            yield dispatch
    finally:
        matcher.destroy()


class ConfirmedReplies(unittest.TestCase):
    setUp = transport.Transport.setUp
    rows = transport.Transport.rows
    deliver = transport.Transport.deliver
    ask = transport.Transport.ask
    ready = transport.Transport.ready

    def test_cancel_after_transport_acceptance_before_ack_keeps_the_first_share(self):
        self.ready()
        preview = self.ask('makina 分享 回忆 1')

        async def accepted(reply, verify):
            verify()
            self.assertEqual(reply.screen.feature.card, preview.screen.feature.card)
            # The media already reached the simulated endpoint. A stale button is
            # processed by another worker before the original transport returns.
            with transport.worker():
                self.assertIn('这次不分享', (await self.deliver('makina 取消分享')).text)

        stamp = self.w.now
        self.ask('makina 确认分享', receive=accepted)
        self.assertEqual(self.rows("SELECT subject,delivered_at FROM makina_visit WHERE page='确认分享'"),
                         [('shared', stamp)])
        self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name='share'"))
        self.w.now += 86400
        self.w.publish(self.w.now - 10)
        self.ask('makina 结算')
        self.assertEqual(self.rows("SELECT occurred_at FROM growth_memory WHERE kind='share'"), [(stamp,)])

    def test_pending_ack_never_resends_after_a_binding_change_and_lease_expiry(self):
        self.ready()
        stamp = self.w.now
        bindings = self.w.fx.state.records
        with patch.object(visits, '_insert', side_effect=sqlite3.OperationalError('synthetic busy')):
            self.assertIsNotNone(self.ask('makina 商店', key='held'))
        self.assertTrue(self.rows("SELECT 1 FROM makina_setting WHERE name LIKE 'visit.retry.%'"))
        self.w.fx.state.records = [(88, *bindings[0][1:])]
        self.w.now += visits.LEASE + 1
        with transport.worker():
            self.assertIsNone(self.ask('makina 商店', key='held'))
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='商店'"))
            self.w.fx.state.records = bindings
            self.assertIsNone(self.ask('makina 商店', key='held'))
        self.assertEqual(self.rows("SELECT delivered_at FROM makina_visit WHERE page='商店'"), [(stamp,)])
        self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name LIKE 'visit.retry.%'"))
        self.assertFalse(self.rows('SELECT 1 FROM makina_send_intent'))

    def test_confirmed_action_cannot_migrate_to_a_different_player_after_intent_expiry(self):
        self.ready()
        with patch.object(visits, '_insert', side_effect=sqlite3.OperationalError('synthetic busy')):
            self.assertIn('习惯提示已关闭', self.ask('makina 习惯提示 关', key='retained').text)
        redelivery.Redelivery.switch(self)
        self.w.now += visits.KEEP_INTENT + 1
        with transport.worker():
            self.assertIsNone(self.ask('makina 习惯提示 关', key='retained'))
            self.assertEqual(self.rows("SELECT player FROM makina_setting WHERE name='habits'"), [('10001',)])
            self.assertEqual(self.rows("SELECT player FROM makina_setting WHERE name LIKE 'visit.retry.%'"),
                             [('10001',)])

    def test_registered_onebot_timeout_plus_revocation_does_not_send_a_second_message(self):
        self.ready()
        w = self.w

        class Timeout(InProcessBot):
            async def send(self, event, message, **kwargs):
                self.sent.append(str(message))
                if len(self.sent) == 1:
                    w.fx.state.virtual = True
                    raise TimeoutError('simulated unconfirmed delivery during account switch')

        bot = Timeout()
        with _registered(w) as dispatch:
            asyncio.run(dispatch(bot, _onebot(w, 'makina 商店')))
            self.assertIn('[CQ:image', bot.sent[0])
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='商店'"))
            self.assertEqual(len(bot.sent), 1)
            w.fx.state.virtual = False
            for _ in range(2):
                asyncio.run(dispatch(bot, _onebot(w, 'makina 商店')))
        self.assertEqual(len(bot.sent), 2)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE page='商店'"), [(1,)])

    def test_sdk_aliases_identify_a_chat_by_its_real_destination(self):
        for kind in ('group', 'channel'):
            at, plain = _event(kind), _event('plain-' + kind)
            actor = helpers.get_identity_key(event=at)
            self.assertEqual(visits.conversation_key(at, actor), visits.conversation_key(plain, actor))
            self.assertEqual(visits.platform_key(at, actor, 'makina'), visits.platform_key(plain, actor, 'makina'))
        first, second = _event('group'), _event('group', group='other')
        self.assertNotEqual(visits.platform_key(first, actor, 'makina'), visits.platform_key(second, actor, 'makina'))

    def test_registered_matcher_sends_only_the_card_referenced_by_the_click(self):
        self.ready()
        w = self.w
        w.fx.state.records.append((2, 'qq_official:100000', *w.fx.state.records[0][2:]))
        qq = WireBot()
        with _registered(w) as dispatch:
            for ordinal, kind in enumerate(('group', 'c2c'), 1):
                def send(text):
                    asyncio.run(dispatch(qq, dispatch_event(kind, text, actor='100000')))
                    return qq.sent[-1][2]

                first = send('makina 分享 回忆 1')
                original = dict(first['actions'])['确认分享']
                preview = send('makina 分享 回忆 1')
                current = dict(preview['actions'])['确认分享']
                self.assertNotEqual(original.reference, current.reference)
                self.assertIn('没有执行', send(str(current))['markdown'].content)
                self.assertIn('已失效', send(original)['markdown'].content)
                self.assertIn('![img#', send(current)['markdown'].content)
                self.assertIn('已失效', send(current)['markdown'].content)
                self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE subject='shared'"), [(ordinal,)])

    def test_same_numeric_id_two_platforms_and_a_real_qq_keyboard(self):
        self.ready()
        w = self.w
        w.fx.state.records.append((2, 'qq_official:100000', *w.fx.state.records[0][2:]))
        one, qq = InProcessBot(), WireBot()

        def event(kind, key, command, group='A'):
            return _event(kind, openid='100000', user='100000', key=key, text=command, group=group)

        with _registered(w) as dispatch:
            asyncio.run(dispatch(qq, event('group', '1', 'makina 分享 回忆 1')))
            destination, room, preview = qq.sent[-1]
            self.assertEqual((destination, room), ('group', 'A'))
            button = dict(_controls(preview))['确认分享']
            self.assertEqual(button, 'makina 确认分享')
            asyncio.run(dispatch(one, _onebot(w, button, key=2)))
            self.assertIn('没有等待确认的预览', one.sent[-1])
            for kind in ('c2c', 'group'):
                asyncio.run(dispatch(qq, event(kind, '2', button, 'B')))
                self.assertIn('已失效', qq.sent[-1][2]['markdown'].content)
            self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE subject='shared'"))
            for kind in ('plain-group', 'group'):
                asyncio.run(dispatch(qq, event(kind, '2', button)))
            self.assertEqual(len(qq.sent), 4)
            kind, room, accepted = qq.sent[-1]
            self.assertEqual((kind, room), ('group', 'A'))
            self.assertIn('![img#', accepted['markdown'].content)
            self.assertEqual(_controls(accepted), [('打开真希奈', 'makina 主页')])
            self.assertNotIn('100000', str(accepted))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE subject='shared'"), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE page='确认分享'"), [(2,)])

    def test_unbound_redelivery_has_only_one_rejection_notice_even_after_binding(self):
        self.ready()
        w = self.w
        known = w.fx.state.records
        w.fx.state.records = []
        bot, one = _OfficialBot(), InProcessBot()
        command = 'makina 习惯提示 关'
        messages = [(bot, _event('group', user='100000', openid='100000', text=command)),
                    (one, _onebot(w, command))]
        before = self.rows("SELECT player,name,value FROM makina_setting ORDER BY player,name")
        with _registered(w) as dispatch:
            for _ in range(2):
                for provider, event in messages:
                    asyncio.run(dispatch(provider, event))
                    self.assertEqual(len(provider.sent), 1)
            w.fx.state.records = known + [(2, 'qq_official:100000', *known[0][2:])]
            for provider, event in messages:
                asyncio.run(dispatch(provider, event))
                self.assertEqual(len(provider.sent), 1)
        self.assertEqual(before, self.rows("SELECT player,name,value FROM makina_setting ORDER BY player,name"))
        self.assertEqual(self.rows("SELECT count(*) FROM makina_refused"), [(2,)])

    def test_registered_route_rejects_ambiguous_identity_before_mutating_the_ledger(self):
        self.ready()
        w = self.w
        w.fx.state.records.append((2, 'qq_official:bound', *w.fx.state.records[0][2:]))
        bot = _OfficialBot()
        before = self.rows("SELECT player,name,value FROM makina_setting ORDER BY player,name")
        with _registered(w) as dispatch:
            asyncio.run(dispatch(bot, _event('c2c', user='unverified', text='makina 习惯提示 关')))
        self.assertFalse(bot.sent)
        self.assertEqual(before, self.rows("SELECT player,name,value FROM makina_setting ORDER BY player,name"))

    def test_cache_failure_keeps_the_original_words_and_referenced_actions_in_one_post(self):
        w = self.w
        w.fx.actor = 'qq_official:bound'
        w.fx.state.records.append((2, w.fx.actor, *w.fx.state.records[0][2:]))
        w.now = ANCHOR + 900
        w.publish(w.now - 60)
        w.fx.offer(w.cards)
        w.deliver()
        self.ask('makina')
        w.practice(3, 5, high_score=884000)
        self.ask('makina 结算')
        qq = WireBot()

        def fallback(command):
            count = len(qq.sent)
            asyncio.run(dispatch(qq, _event('group', key=f'media-{count}', text=command)))
            self.assertEqual(len(qq.sent), count + 1)
            kind, address, packet = qq.sent[-1]
            self.assertEqual((kind, address), ('group', 'room'))
            self.assertEqual(packet['msg_type'], 2)
            self.assertFalse(packet['media'] or qq.uploads)
            return packet

        with _registered(w) as dispatch, patch.object(
                messages, 'cache_markdown_image_url', side_effect=OSError('unavailable synthetic cache')):
            for command in ('makina 适用目标', 'makina 自主练习', 'makina 回信'):
                if command == 'makina 回信':
                    w.now += 7 * 86400
                # Compare inside the same real QQ group and sender scope.
                original = self.ask(command, event=_event('group', key='original', text=command))
                packet = fallback(command)
                if command == 'makina 回信':
                    self.assertIn('回忆解锁 · 第一封回信', original.text)
                from taiko_bot.makina.presentation.inline import clickable
                shown = clickable(original.text, original.controls).removesuffix('\n本次收获\n回忆解锁 · 第一封回信')
                self.assertTrue(packet['markdown'].content.startswith(shown))
                wire = dict(_controls(packet))
                choices = [(command, wire[label]) for label, command in original.controls
                           if command.startswith('makina 加入清单 ')]
                for action, press in choices:
                    self.assertNotIn(action, packet['markdown'].content)
                    self.assertRegex(press, r'^makina 加入第[0-9]+首$')
                self.assertGreaterEqual(len(choices), 2)
            self.assertTrue(any(action.startswith('makina 加入清单 目标') for action, _ in choices))
            self.assertTrue(any(action.startswith('makina 加入清单 自主') for action, _ in choices))
            for _, press in choices:
                self.assertIn('加好了', fallback(press)['markdown'].content)

    def test_group_and_private_fallback_avoid_split_media_post_and_keep_the_share_anonymous(self):
        self.ready()
        w = self.w
        w.fx.state.records.append((2, 'qq_official:bound', *w.fx.state.records[0][2:]))
        publish, secret = w.fx.publish, '合成昵称青柠'
        w.fx.publish = lambda doc: publish(dict(doc, profile=dict(mydon_name=secret)))
        w.publish(w.now - 3)
        self.assertEqual(self.ask('makina 个人回忆').player, secret)

        def revoke():
            # Previous file_image fallback awaited upload without a new
            # authorization fence before post_group_messages or post_c2c_messages.
            w.fx.state.virtual = True

        with _registered(w) as dispatch, patch.object(
                messages, 'cache_markdown_image_url', side_effect=OSError('unavailable synthetic cache')):
            for kind, address in (('group', 'room'), ('c2c', 'bound')):
                with self.subTest(kind=kind):
                    bot = WireBot()
                    asyncio.run(dispatch(bot, _event(kind, key='1', text='makina 分享 回忆 1')))
                    self.assertFalse(bot.uploads)
                    self.assertEqual(len(bot.sent), 1)
                    preview = bot.sent[0][2]
                    self.assertIn('还没有分享', preview['markdown'].content)
                    button = dict(_controls(preview))['确认分享']
                    self.assertEqual(button, 'makina 确认分享')
                    asyncio.run(dispatch(bot, _event(kind, key='2', text=button)))
                    self.assertEqual(len(bot.sent), 2)
                    self.assertFalse(bot.uploads)
                    self.assertEqual(_controls(bot.sent[1][2]), [('打开真希奈', 'makina 主页')])
                    for target, destination, packet in bot.sent:
                        self.assertEqual((target, destination, packet['msg_type']), (kind, address, 2))
                        self.assertFalse(packet['media'])
                        body = packet['markdown'].content
                        self.assertIn('合成曲', body)
                        for hidden in (secret, w.fx.player, w.fx.actor, '#', '星砂', '羁绊'):
                            self.assertNotIn(hidden, body)

    def test_revocation_during_cache_failure_forbids_even_the_text_fallback(self):
        self.ready()
        w = self.w
        w.fx.state.records.append((2, 'qq_official:bound', *w.fx.state.records[0][2:]))

        def revoke(*args, **kwargs):
            w.fx.state.virtual = True
            raise OSError('revoked during synthetic publication')

        with _registered(w) as dispatch, patch.object(messages, 'cache_markdown_image_url', revoke):
            for kind in ('group', 'c2c'):
                w.fx.state.virtual = False
                bot = _OfficialBot()
                asyncio.run(dispatch(bot, _event(kind, text='makina 商店')))
                self.assertTrue(w.fx.state.virtual)
                self.assertFalse(bot.sent or bot.uploads)
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='商店'"))
