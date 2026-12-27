"""End-to-end synthetic QQ choices and negative tests. No real endpoints or balances."""
import asyncio
import os
import re
import tempfile
import unittest
from uuid import uuid4

from nonebot.adapters.qq.config import Intents
from nonebot.adapters.qq.event import InteractionCreateEvent
from experience_r2 import Room
from experience_wardrobe import savings_more
from test_hotfix_0521 import packet
from test_r2c_transport_audit import _OfficialBot, _event
from taiko_bot.makina import service, visits
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.runtime.player.makina_recipient import addressed_to_bot
from taiko_bot.runtime.player.makina_keyboard import build_keyboard


class Buttons(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = w = Room(temp.name, sheet_at=ANCHOR + 900)
        await self.ask('makina')
        w.practice(3, 5, high_score=885000)
        await self.ask('makina 结算')

    async def ask(self, command, *, kind='group', room='one', actor='me', bot='2', key=None, send=None, rotate=None):
        w, replies = self.w, []
        event = _event(kind, group=room, openid=actor, user=actor, key=key or uuid4().hex, text=command)

        async def post(reply, verify):
            if verify:
                verify()
            replies.append(reply)
            if send:
                return await send(reply)

        await service.handle_text(w.fx.actor, command, w.fx.reader, w.engine, None, clock=lambda: w.now,
            send_rendered=post, request_key=visits.platform_key(event, actor, command),
            qq_buttons=True, bot_id=bot, conversation=visits.conversation_key(event, actor), rotate=rotate)
        self.assertLessEqual(len(replies), 1)
        return replies[0] if replies else None

    def pick(self, reply, key):
        board = build_keyboard(reply.controls, issued=reply.keyboard)
        nodes = [node for row in board.content.rows for node in row.buttons]
        self.assertLessEqual(len(nodes), 10)
        for node in nodes:
            self.assertTrue(node.action.enter)
            self.assertEqual(node.action.type, 2)
            self.assertNotRegex(str(node), r'[~#]|[a-f0-9]{12}|[\u200b-\u200f\u2060-\u206f\ufeff]')
        return next(node.action.data for node in nodes if node.render_data.label == key)

    def rows(self, query):
        with self.w.engine.ledger.snapshot() as db:
            return [tuple(row) for row in db.execute(query)]

    async def test_unknown_delivery_scope_legacy_replay_and_same_second_rebuild(self):
        stale = self.pick(await self.ask('makina 自主练习'), '加入第 1 首')
        self.assertRegex(stale, '练习册第[0-9]+页 加入第1首')
        for args in (dict(kind='c2c'), dict(room='two'), dict(actor='peer'), dict(bot='another')):
            self.assertIn('已失效', (await self.ask(stale, **args)).text)
        self.assertFalse(self.rows('SELECT * FROM practice_checklist'))
        self.w.engine = GrowthEngine(self.w.engine.ledger.path)
        added = await self.ask(stale, kind='plain-group', key='same')
        self.assertIn('加好了', added.text)
        self.assertIsNone(await self.ask(stale, key='same'))
        self.assertIn('已失效', (await self.ask(stale)).text)
        prompt = await self.ask(self.pick(added, '清空清单'))
        cancel = self.pick(prompt, '取消清空')
        clear = self.pick(prompt, '确认清空')
        await self.ask(cancel)
        self.assertIn('已失效', (await self.ask(clear)).text)
        old = self.pick(await self.ask('makina 清空清单'), '确认清空')
        before = self.rows('SELECT * FROM practice_checklist')
        await self.ask('makina 确认清空清单')
        await self.ask(self.pick(await self.ask('makina 自主练习'), '加入第 1 首'))
        self.assertEqual(before, self.rows('SELECT * FROM practice_checklist'))
        self.assertIn('已失效', (await self.ask(old)).text)
        self.assertEqual(before, self.rows('SELECT * FROM practice_checklist'))

    async def test_rows_top_remove_and_separate_practice(self):
        page = await self.ask('makina 自主练习')
        await self.ask(self.pick(page, '加入第 1 首'))
        added = await self.ask(self.pick(page, '加入第 2 首'))
        before = self.rows('SELECT chart FROM practice_checklist ORDER BY position')
        self.assertEqual(len(set(before)), 2)
        remove = await self.ask(self.pick(added, '选择移出'))
        top = await self.ask(self.pick(added, '选择置顶'))
        result = await self.ask(self.pick(top, '先练编号 2'))
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist ORDER BY position'), before[::-1])
        self.assertIn('已失效', (await self.ask(self.pick(remove, '移出编号 1'))).text)
        remove = await self.ask(self.pick(result, '选择移出'))
        await self.ask(self.pick(remove, '移出编号 1'))
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist'), before[1:])

    async def test_preview_timeout_replacement_expiry_cancel_and_concurrent_confirmation(self):
        captured = []

        async def lost(reply):
            captured.append(reply)
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            await self.ask('makina 分享 回忆 1', send=lost)
        self.assertIn('已失效', (await self.ask(self.pick(captured[0], '确认分享'))).text)
        old = await self.ask('makina 分享 回忆 1')
        new = await self.ask('makina 分享 回忆 1')
        for label in ('确认分享', '取消分享'):
            self.assertIn('已失效', (await self.ask(self.pick(old, label))).text)
        cancelled = await self.ask(self.pick(new, '取消分享'))
        fresh = await self.ask(self.pick(cancelled, '重新预览'))
        self.w.now += 601
        self.assertIn('已失效', (await self.ask(self.pick(fresh, '确认分享'))).text)
        fresh = await self.ask('makina 分享 回忆 1')
        click = self.pick(fresh, '确认分享')
        pair = await asyncio.gather(self.ask(click), self.ask(click))
        self.assertEqual(sum('已失效' in r.text for r in pair), 1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE subject='shared'"), [(1,)])

    async def test_trade_renew_price_cancellation_and_double_click(self):
        savings_more(self.w)
        preview = await self.ask('makina 试穿 301')
        before = self.rows('SELECT * FROM purchase')
        original = await self.ask(self.pick(preview, '核对价格'))
        renewed = await self.ask('makina 商品 301')
        self.assertEqual(before, self.rows('SELECT * FROM purchase'))
        self.assertIn('已失效', (await self.ask(self.pick(original, '确认兑换'))).text)
        with self.w.engine.ledger.transaction() as db:
            db.execute('UPDATE purchase_quote SET price=price+1')
        self.assertIn('已失效', (await self.ask(self.pick(renewed, '确认兑换'))).text)
        next_quote = await self.ask('makina 商品 301')
        await self.ask(self.pick(next_quote, '取消兑换'))
        self.assertFalse(self.rows('SELECT * FROM purchase_quote'))
        self.assertIn('已失效', (await self.ask(self.pick(next_quote, '确认兑换'))).text)
        self.assertEqual(before, self.rows('SELECT * FROM purchase'))
        quote = await self.ask('makina 商品 301')
        self.assertIn('星砂', quote.text)
        click = self.pick(quote, '确认兑换')
        pair = await asyncio.gather(self.ask(click), self.ask(click))
        self.assertEqual(sum('已失效' in r.text for r in pair), 1)
        self.assertEqual(len(self.rows('SELECT * FROM purchase')), len(before) + 1)

    async def test_real_image_text_fallback_and_preferences(self):
        for kind in ('group', 'c2c'):
            reply = await self.ask('makina 自主练习', kind=kind)
            normal, ink = await packet(self.w, reply, kind, None)
            fallback, _ = await packet(self.w, reply, kind, None, 'cache')
            self.assertEqual(normal['keyboard'], fallback['keyboard'])
            self.assertNotIn('发送指令', ink)
            self.assertIn(reply.heading, ink)
            self.assertIn(reply.heading, fallback['markdown'])
            self.assertNotIn('加入清单 自主', fallback['markdown'])
            self.assertNotIn('加入清单 自主', ink)
        menu = await self.ask('makina 偏好')
        for key in ('练习方向', '练习强度'):
            options = await self.ask(self.pick(menu, key))
            click = next(cmd for label, cmd in options.keyboard if '已选' not in label and '第' in cmd and '换一批' not in cmd)
            self.assertNotIn('失效', (await self.ask(click)).text)
            self.assertIn('失效', (await self.ask(click)).text)

    async def test_rotation_claimed_only_once(self):
        from unittest.mock import patch
        seen = []

        async def rotate(grant, claim):
            await asyncio.to_thread(claim)
            seen.append(True)

        with patch('taiko_bot.makina.editions.sheet', return_value='original'):
            prompt = await self.ask('makina 偏好')
            key = self.pick(prompt, '换一批')
            self.assertNotEqual(key, '推荐歌曲 换一批')
            await asyncio.gather(self.ask(key, rotate=rotate), self.ask(key, rotate=rotate))
            prompt = await self.ask('makina 偏好')
        with patch('taiko_bot.makina.editions.sheet', return_value='changed'):
            self.assertIn('已失效', (await self.ask(self.pick(prompt, '换一批'), rotate=rotate)).text)
        self.assertEqual(seen, [True])

    async def test_callback_permission_is_not_assumed_in_either_scene(self):
        for enabled in (False, True):
            self.assertEqual(bool(Intents(interaction=enabled).to_int() & (1 << 26)), enabled)
            for chat in (1, 2):
                event = InteractionCreateEvent(id='event', type=11, version=1, timestamp='1', scene='bot',
                    chat_type=chat, application_id='2', group_member_openid='member', user_openid='private',
                    group_openid='room', data=dict(resolved=dict(button_id='makina_0', button_data='makina 兑换 301')))
                self.assertFalse(addressed_to_bot(_OfficialBot(), event))
                self.assertEqual(event.get_user_id(), 'member' if chat == 1 else 'private')
        self.assertFalse(self.rows('SELECT * FROM purchase'))
