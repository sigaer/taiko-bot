"""Synthetic transports and actual process loss. No QQ connection or image publication."""
import asyncio
from contextlib import contextmanager
import os
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from weakref import WeakValueDictionary

from experience_r2 import Room
from legacy_buttons import old_actions
from taiko_bot.makina import service, sharing, visits
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.presentation.canvas import Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.runtime.player.makina_keyboard import build_keyboard


@contextmanager
def worker():
    with patch.multiple(service, _PLAYER_LOCKS=WeakValueDictionary(), _ACTOR_LOCKS=WeakValueDictionary(),
                        _UNSAVED={}):
        yield


class Transport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.addCleanup(service._UNSAVED.clear)
        self.w = Room(temp.name)
        self.seq = 0

    def rows(self, sql, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(sql, args)]

    async def deliver(self, text='makina', *, room='A', key=None, receive=None, event=None):
        w = self.w
        self.seq += 1
        if event is None:
            event = SimpleNamespace(group_openid=room, id=key or str(self.seq))
        seen = []

        async def send(reply, verify):
            verify()
            seen.append(reply)
            if receive:
                return await receive(reply, verify)

        await service.handle_text(w.fx.actor, text, w.fx.reader, w.engine, None, send_rendered=send, clock=lambda: w.now,
                                  request_key=visits.platform_key(event, w.fx.actor, text),
                                  conversation=visits.conversation_key(event, w.fx.actor))
        self.assertLessEqual(len(seen), 1)
        return seen[0] if seen else None

    def ask(self, *args, **options):
        return asyncio.run(self.deliver(*args, **options))

    def ready(self):
        self.ask()
        self.w.practice(10, high_score=945000)
        self.ask()

    def test_send_lease_uses_lock_time_and_includes_slow_commit(self):
        self.ask()
        ledger = self.w.engine.ledger
        transaction = ledger.transaction

        @contextmanager
        def stagger(**options):
            nonlocal pending
            claim = pending and options.get('receipt')
            if claim:
                pending = False
                self.w.now += before
            with transaction(**options) as tx:
                yield tx
                if claim:
                    stamp, = tx.execute("SELECT claimed_at FROM makina_send_intent "
                                        "WHERE event_key LIKE 'request/%'").fetchone()
                    self.assertEqual(stamp, self.w.now)
                    self.w.now += during

        half = visits.LEASE // 2
        for before, during, renewals in [(half+1, 0, 0), (0, half+1, 1), (half+1, half+1, 1)]:
            pending = True
            with self.subTest(before=before, during=during), patch.object(ledger, 'transaction', stagger), \
                    patch.object(visits, 'renew_read', wraps=visits.renew_read) as renew:
                self.assertTrue(self.ask())
                self.assertFalse(pending)
                self.assertEqual(renew.call_count, renewals)

    def test_scope_covers_platform_sender_and_room_and_never_contains_the_ids(self):
        actor = 'private-user-123456'
        events = (SimpleNamespace(group_openid='private-group-4523'), SimpleNamespace(group_id='private-group-4523'),
                  SimpleNamespace(guild_id='room', channel_id='private-group-4523'), SimpleNamespace(),
                  SimpleNamespace(guild_id='other', channel_id='private-group-4523'))
        scopes = {visits.conversation_key(event, who) for event in events for who in [actor, 'another']}
        self.assertEqual(len(scopes), 10)
        self.assertTrue(all(len(key) == 64 and 'private' not in key for key in scopes))

    def test_only_a_delivered_preview_in_the_same_chat_is_confirmable(self):
        self.ready()

        async def lost(*args):
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            self.ask('makina 分享 回忆 1', receive=lost)
        self.assertIsNone(self.ask('makina 确认分享').card)
        name = '不应在分享里'
        before = self.w.fx.publish
        self.w.fx.publish = lambda current: before(dict(current, profile={'mydon_name': name}))
        self.w.publish(self.w.now - 3)
        preview = self.ask('makina 分享 回忆 1')
        self.assertIsNotNone(preview.card)
        self.assertIsNone(self.ask('makina 确认分享', room='B').card)
        self.assertIn('没有等待确认', self.ask('makina 取消分享', room='B').text)
        sent = self.ask('makina 确认分享')
        for image in (preview, sent):
            self.assertIsNotNone(image.card)
            self.assertEqual(image.player, '')
            self.assertFalse(hasattr(image.screen, 'profile'))
            self.assertNotIn(name, repr(image))
            self.assertNotIn(self.w.fx.player, repr(image))
        self.assertIn('这次不分享', self.ask('makina 取消分享').text)
        self.assertIsNone(self.ask('makina 确认分享').card)

    def test_old_buttons_cannot_confirm_or_cancel_a_replacement_preview_even_of_the_same_card(self):
        self.ready()
        original = self.ask('makina 分享 回忆 1')
        buttons = old_actions(self.w, original)
        self.assertNotIn('#', str(original.controls))
        self.assertTrue(build_keyboard(original.controls))
        self.assertRegex(buttons['确认分享'], r'^makina 确认分享 #[0-9a-f]{12}$')
        replacement = self.ask('makina 分享 回忆 1')
        self.assertNotEqual(old_actions(self.w, replacement)['确认分享'], buttons['确认分享'])
        self.assertIsNone(self.ask(buttons['确认分享']).card)
        cancel = next(value for value in buttons.values() if value.startswith('makina 取消分享'))
        self.assertIn('没有等待确认', self.ask(cancel).text)
        sent = self.ask(old_actions(self.w, replacement)['确认分享'])
        self.assertEqual(sent.screen.feature.card, replacement.screen.feature.card)

    def test_replaced_preview_even_of_identical_content_cannot_pass_a_send_fence(self):
        self.ready()
        self.ask('makina 分享 回忆 1')

        async def late(reply, verify):
            with worker():
                await self.deliver('makina 分享 回忆 1')
            verify()

        with self.assertRaisesRegex(ValueError, '分享预览'):
            self.ask('makina 确认分享', receive=late)
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='确认分享'"))

    def test_cancellation_and_expiry_are_rechecked_after_render_before_send(self):
        self.ready()
        for mode in ('cancel', 'expired'):
            self.ask('makina 分享 回忆 1')

            async def late(reply, verify):
                if mode == 'cancel':
                    with worker():
                        await self.deliver('makina 取消分享')
                else:
                    self.w.now += sharing.TTL + 1
                verify()

            with self.assertRaisesRegex(ValueError, '分享预览'):
                self.ask('makina 确认分享', receive=late)
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='确认分享'"))

    def test_confirmed_reply_survives_process_exit_and_recovers_atomically(self):
        self.ask()
        w = self.w
        w.practice(10, high_score=945000)
        pid = os.fork()
        if not pid:
            try:
                with patch.object(visits, '_insert', side_effect=sqlite3.OperationalError('database is locked')):
                    got = self.ask(key='recover')
                    if got and '945,000' in got.text:
                        os._exit(12)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 12)
        waiting = "SELECT value FROM makina_setting WHERE name LIKE 'visit.retry.%'"
        pending = self.rows(waiting)
        self.assertEqual(len(pending), 1)
        self.assertNotIn(w.fx.actor, pending[0][0])
        self.assertNotIn('945,000', pending[0][0])
        rewards = self.rows('SELECT * FROM reward ORDER BY id')
        self.assertEqual(self.rows('SELECT count(*) FROM makina_visit'), [(1,)])
        with patch.object(visits, 'write', side_effect=sqlite3.OperationalError('busy')), self.assertRaises(
                sqlite3.OperationalError):
            self.ask(key='recover')
        self.assertEqual(self.rows(waiting), pending)
        self.assertEqual(self.rows('SELECT count(*) FROM makina_visit'), [(1,)])
        w.now += 120
        self.assertIsNone(self.ask(key='recover'))
        self.assertFalse(self.rows(waiting))
        self.assertEqual(self.rows('SELECT count(*),max(delivered_at) FROM makina_visit'), [(2, w.now - 120)])
        self.assertFalse(self.rows('SELECT * FROM makina_send_intent'))
        self.assertNotIn('945,000', self.ask().text)
        self.assertEqual(self.rows('SELECT * FROM reward ORDER BY id'), rewards)

    def test_deferred_confirmation_cannot_cross_a_rebinding(self):
        self.ask()
        with patch.object(visits, '_insert', side_effect=sqlite3.OperationalError('busy')):
            self.ask(key='held')
        self.assertFalse(service._UNSAVED)
        bindings = self.w.fx.state.records
        self.w.fx.state.records = [(88, *bindings[0][1:])]
        self.ask()
        self.assertTrue(self.rows("SELECT 1 FROM makina_setting WHERE name LIKE 'visit.retry.%'"))
        self.w.fx.state.records = []
        with self.assertRaises(NativeReadError):
            self.ask()
        self.w.fx.state.records = bindings
        self.assertIsNone(self.ask(key='held'))
        self.assertFalse(self.rows("SELECT 1 FROM makina_setting WHERE name LIKE 'visit.retry.%'"))

    def test_transport_redelivery_cannot_repeat_an_old_mutation_after_a_timeout(self):
        self.ready()

        async def lost(*args):
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            self.ask('makina 收藏回忆 1', key='original', receive=lost)
        self.assertIn('已移出收藏', self.ask('makina 取消收藏 1').text)
        self.assertIsNone(self.ask('makina 收藏回忆 1', key='original'))
        self.assertEqual(self.rows('SELECT favorite_at FROM personal_memory WHERE number=1'), [(None,)])
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE page='收藏回忆'"))
        self.assertIn('放进收藏', self.ask('makina 收藏回忆 1').text)

    def test_parallel_duplicate_ordinary_and_mutating_messages(self):
        self.ready()

        async def duel(text):
            started, release = asyncio.Event(), asyncio.Event()

            async def delayed(*args):
                started.set()
                await release.wait()

            first = asyncio.create_task(self.deliver(text, key='duplicate', receive=delayed))
            await asyncio.wait_for(started.wait(), 5)
            try:
                with worker():
                    self.assertIsNone(await asyncio.wait_for(self.deliver(text, key='duplicate'), 5))
            finally:
                release.set()
                self.assertIsNotNone(await first)
            self.assertIsNone(await self.deliver(text, key='duplicate'))

        for command in ('makina 商店', 'makina 收藏回忆 1'):
            asyncio.run(duel(command))
        self.assertFalse(self.rows('SELECT * FROM makina_send_intent'))
        self.assertEqual(self.rows("SELECT count(*) FROM makina_visit WHERE page IN ('商店','收藏回忆')"), [(2,)])


class Controls(unittest.TestCase):
    def test_malformed_label_command_or_parameter_is_refused(self):
        for command in ('@any', 'makina\n确认分享', 'makina 不存在', 'makina 称呼 [CQ:at,qq=all]',
                        'makina 称呼 <@1>', 'makina 收藏回忆 -1', 'https://example.invalid/'):
            with self.subTest(command=command), self.assertRaises(UnsafeCopy):
                build_keyboard((('详情', command),))
        for label in ('[CQ:at,qq=all]', '<@everyone>', '内容\u202e', '第一行\n第二行'):
            with self.subTest(label=label), self.assertRaises(UnsafeCopy):
                build_keyboard(((label, 'makina'),))
        for command in ('makina 自主练习', 'makina 主题', 'makina 清单', 'makina 羁绊', 'makina 偏好'):
            action = build_keyboard((('看看', command),)).content.rows[0].buttons[0].action
            self.assertEqual((action.type, action.permission.type, action.data), (2, 2, command))

    def test_star_and_rank_never_split_on_the_weekly_letter(self):
        canvas = Canvas(Fonts(available_font('/unused')))
        sentence = '最想记住的，是1月25日的《逆风纸飞机》（鬼谱 · 10★）。个人最佳从 832,000 到 832,500 分，多了 500 分。'
        for width in range(340, 950, 3):
            lines = canvas.wrap(sentence, 32, 'medium', width)
            self.assertTrue(any('10★）。' in line for line in lines), lines)
            self.assertTrue(all(canvas.measure(line, 32) <= width + .01 for line in lines))

    def test_short_final_line_moves_at_a_sentence_boundary_when_the_phrase_fits(self):
        canvas = Canvas(Fonts(available_font('/unused')))
        first, last = '可以单件换，也可以一次收齐，价格一样。', '换季后转入档案商店，原价不变。'
        for cut in (1, 2, 3):
            width = canvas.measure((first + last)[:-cut], 26)
            self.assertEqual(canvas.wrap(first + last, 26, 'medium', width), [first, last])
        self.assertEqual(canvas.wrap(first + '\n好。', 26, 'medium', width), [first, '好。'])
        for space in ('', ' '):
            last = '当前最佳 898,900' + space + '分。'
            width = canvas.measure((first + last)[:-2], 26)
            self.assertEqual(canvas.wrap(first + last, 26, 'medium', width), [first, last])

    def test_user_supplied_profile_text_drops_mentions_links_and_opaque_ids(self):
        from taiko_bot.makina.presentation.safety import safe_name
        for attack in ('[CQ:at,qq=132019]', '<@!132019>', '<qqbot-at-user id="132019" />',
                       '![img](https://example.invalid/132019)', 'https://example.invalid/132019',
                       '@everyone', '@全体成员'):
            self.assertEqual(safe_name('小鼓 ' + attack + ' 夏'), '小鼓 夏')


class Official(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = Room(temp.name)
        asyncio.run(self.w.reply('makina'))
        self.w.practice(10, high_score=945000)
        self.event = SimpleNamespace(group_openid='synthetic-qq', id='official-id')
        self.sent = []

    def request(self, *, key='inbound', fail=None, cache=None, render=True):
        from nonebot.exception import FinishedException
        from taiko_bot.runtime.player import makina
        from taiko_bot.runtime.player.center import helpers, messages

        async def send(message):
            self.sent.append(message)
            if fail:
                fail()

        async def finish():
            raise FinishedException

        async def deliver(reply, verify):
            await makina.send_verified(helpers, SimpleNamespace(send=send, finish=finish), self.event,
                                       reply.text, verify, controls=reply.controls, image=render, reply=reply)

        w = self.w
        cache = cache or (lambda *a, **kw: 'https://example.invalid/qa')
        with patch.object(messages, 'cache_markdown_image_url', cache), patch.object(
                messages, '_send_qq_proactive', side_effect=AssertionError('unauthorized second path')):
            return asyncio.run(service.handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, None,
                                 send_rendered=deliver, clock=lambda: w.now, request_key=key,
                                 conversation=visits.conversation_key(self.event, w.fx.actor)))

    def received(self):
        with self.w.engine.ledger.snapshot() as conn:
            return conn.execute("SELECT count(*) FROM makina_visit WHERE request_key='inbound'").fetchone()[0]

    def test_official_image_keyboard_and_one_confirmed_delivery(self):
        self.request()
        self.request()
        self.assertEqual((len(self.sent), self.received()), (1, 1))
        self.assertTrue(self.sent[0]['markdown'])
        self.assertTrue(self.sent[0]['keyboard'])

    def test_unknown_send_has_no_receipt_no_fallback_and_retry_never_repays(self):
        from taiko_bot.runtime.player import makina

        def timeout():
            raise TimeoutError('synthetic unconfirmed transport')

        with self.assertRaises(makina.DeliveryFailed):
            self.request(fail=timeout)
        self.assertEqual((len(self.sent), self.received()), (1, 0))
        before = self.w.engine.rebuild(self.w.fx.player)
        with patch.object(makina, 'render_text_image', side_effect=OSError('synthetic no font')):
            self.request()
        self.assertEqual((len(self.sent), self.received()), (2, 1))
        self.assertEqual(before, self.w.engine.rebuild(self.w.fx.player))
        self.assertIn('945,000', str(self.sent[1]))
        self.assertTrue(self.sent[1]['keyboard'])

    def test_authorization_changed_during_upload_never_sends_or_acks(self):
        def revoke(*args, **kwargs):
            self.w.fx.state.virtual = True
            return 'https://example.invalid/revoked'

        with self.assertRaises(NativeReadError):
            self.request(cache=revoke)
        self.assertEqual((len(self.sent), self.received()), (0, 0))
