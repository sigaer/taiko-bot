"""End-to-end synthetic QQ choices and negative tests. No real endpoints or balances."""
import asyncio
import os
import tempfile
import unittest

from nonebot.adapters.qq.config import Intents
from nonebot.adapters.qq.event import InteractionCreateEvent
from experience_r2 import Room
from experience_wardrobe import savings_more
from test_hotfix_0521 import packet
from test_r2c_transport_audit import _OfficialBot
from qq_roundtrip import WireBot, event as dispatched, args, Press
from taiko_bot.makina import service, visits
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.runtime.player.makina_recipient import addressed_to_bot
from taiko_bot.runtime.player.makina_keyboard import build_keyboard


class Buttons(unittest.IsolatedAsyncioTestCase):
    async def test_unquoted_legacy_numbers_cannot_authorize_a_write(self):
        savings_more(self.w)
        quote = await self.ask('makina 商品 301')
        for old in ('makina 确认兑换 301', 'makina 兑换 301'):
            self.assertEqual((await self.ask(old)).screen.feature.piece.art, 'winter_palette')
            self.assertFalse(self.rows('SELECT * FROM purchase'))
        paid = await self.ask(self.pick(quote, '确认兑换'))
        await self.ask('makina 装备 301')
        self.assertFalse(self.rows('SELECT * FROM equipped_item'))
        await self.ask(self.pick(paid, '换上'))
        await self.ask('makina 卸下 配色')
        self.assertEqual(self.rows('SELECT item_id FROM equipped_item'), [('winter_palette',)])
        await self.ask('makina 加入清单 推荐')
        practice = await self.ask('makina 加入清单 自主 1')
        self.assertFalse(self.rows('SELECT * FROM practice_checklist'))
        added = await self.ask(self.pick(practice, '加入第 1 首'))
        before = self.rows('SELECT * FROM practice_checklist')
        menu = await self.ask('makina 移出清单 1')
        self.assertTrue(before)
        self.assertEqual(before, self.rows('SELECT * FROM practice_checklist'))
        self.assertIn('选择移出', dict(added.keyboard))
        await self.ask(self.pick(menu, '移出第1首'))
        self.assertFalse(self.rows('SELECT * FROM practice_checklist'))

    async def test_short_ack_race_uses_only_the_delivered_card(self):
        from unittest.mock import patch
        from taiko_bot.makina import editions
        from taiko_bot.runtime.qq_reference import _index
        wire = WireBot()
        shelf = await self.ask('makina 自主练习', wire=wire)
        click = self.pick(shelf, '加入第 1 首')
        key = editions.PREFIX + 'q' + _index(wire.index)
        with self.w.engine.ledger.transaction() as conn:
            record = conn.execute('SELECT value FROM makina_setting WHERE name=?', (key,)).fetchone()[0]
            conn.execute('DELETE FROM makina_setting WHERE name=?', (key,))

        def complete(delay):
            self.w.now += 1
            with self.w.engine.ledger.transaction() as conn:
                editions.acknowledge(conn, self.w.fx.player, record, self.w.now)

        with patch('time.sleep', side_effect=complete) as wait:
            self.assertIn('加好了', (await self.ask(click)).text)
            wait.assert_called_once()
        self.assertIn('已失效', (await self.ask(click)).text)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM practice_checklist'), [(1,)])

    async def test_titles_legacy_recovery_and_preview_with_pending_score(self):
        savings_more(self.w)
        titles = await self.ask('makina 商店')
        name, trial = titles.keyboard[0]
        self.assertEqual(trial, 'makina 试戴 ' + name)
        preview = await self.ask(self.pick(titles, name))
        self.assertEqual(preview.screen.feature.piece.name, name)
        self.assertFalse(self.rows('SELECT * FROM purchase_quote'))
        quote = await self.ask(self.pick(preview, '核对价格'))
        price = self.rows('SELECT * FROM purchase_quote')
        self.assertTrue(price)
        self.w.practice(10, high_score=945000)
        practice = self.rows('SELECT * FROM practice_event')
        before = self.balance()
        page = await self.ask('makina 试穿 初雪蓝')
        self.assertEqual(page.screen.feature.look.palette, 'winter_palette')
        self.assertEqual(self.rows('SELECT * FROM practice_event'), practice)
        self.assertEqual(self.balance(), before)
        self.assertEqual(self.rows('SELECT * FROM purchase_quote'), price)
        self.assertIn('没有执行', (await self.ask('makina 取消兑换')).text)
        self.assertEqual(self.rows('SELECT * FROM purchase_quote'), price)
        stale = await self.ask(self.pick(quote, '取消兑换'))
        self.assertIn('已失效', stale.text)
        self.assertEqual(self.rows('SELECT * FROM purchase_quote'), price)
        self.assertEqual(self.balance(), before)
        await self.ask('makina 结算')
        fresh = await self.ask(trial)
        updated = await self.ask(self.pick(fresh, '核对价格'))
        await self.ask(self.pick(updated, '取消兑换'))
        self.assertFalse(self.rows('SELECT * FROM purchase_quote'))

    def test_ambiguous_catalogue_needs_category_or_theme(self):
        from dataclasses import replace
        from taiko_bot.makina import public_preview, wardrobe_catalog
        products = [replace(wardrobe_catalog.BY_NUMBER[n], name='同名') for n in (301, 302, 311)]
        index = public_preview.names(products)
        self.assertEqual(index['冬日暖雪 配色 同名'], products[0])
        self.assertEqual(index['背景 同名'], products[1])
        self.assertEqual(index['樱色鼓点 配色 同名'], products[2])
        self.assertNotIn('同名', index)
        for number in public_preview.BY_NUMBER:
            command = service.parse(public_preview.command(number))
            self.assertTrue(command.public_preview)
            self.assertEqual(command.number, number)
            self.assertEqual(command.verb, 'view')

    async def test_public_preview_wire_and_trade(self):
        savings_more(self.w)
        for kind in ('group', 'c2c'):
            before = self.balance()
            items = self.rows('SELECT item_id FROM inventory_entitlement')
            for category in ('配色', '背景'):
                shop = await self.ask('makina 商店 ' + category, kind=kind, wire=WireBot(index=''))
                normal, _ = await packet(self.w, shop, kind, None)
                fallback, _ = await packet(self.w, shop, kind, None, 'cache')
                self.assertEqual(normal['keyboard'], fallback['keyboard'])
                for index in (0, 1, 0):
                    label, text = shop.keyboard[index]
                    name = label.removeprefix('试穿')
                    click = self.pick(shop, label)
                    self.assertEqual(text, 'makina 试穿 ' + name)
                    self.assertFalse(hasattr(click, 'reference'))
                    preview = await self.ask(click, kind=kind)
                    self.assertEqual(preview.screen.feature.piece.name, name)
                    self.assertEqual(getattr(preview.screen.feature.look, preview.screen.feature.piece.kind),
                                     preview.screen.feature.piece.art)
                    self.assertEqual(self.rows('SELECT * FROM purchase_quote'), [])
                    quote = await self.ask(self.pick(preview, '核对价格'), kind=kind)
                    self.assertEqual(self.rows('SELECT item_id FROM purchase_quote'), [(preview.screen.feature.piece.art,)])
                    await self.ask(self.pick(quote, '取消兑换'), kind=kind)
            self.assertEqual(self.balance(), before)
            self.assertEqual(self.rows('SELECT item_id FROM inventory_entitlement'), items)
            self.assertFalse(self.rows('SELECT * FROM purchase_quote'))

    async def test_preview_rejects_conflicts_and_unknown_objects(self):
        for text in ('makina 试穿第1件', 'makina 试穿 初雪', Press('makina 试穿 初雪蓝', 'wrong==')):
            notice = await self.ask(text)
            self.assertIn('没有执行', notice.text)
            fresh = await self.ask(self.pick(notice, '重新选装扮'))
            self.assertTrue(any(t.startswith('makina 试穿 ') for _, t in fresh.keyboard))
        self.assertFalse(self.rows('SELECT * FROM purchase_quote'))

    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = w = Room(temp.name, sheet_at=ANCHOR + 900)
        self.messages = {}
        await self.ask('makina')
        w.practice(3, 5, high_score=885000)
        await self.ask('makina 结算')

    async def ask(self, command, *, kind='group', room='one', actor='me', bot='2', key=None, send=None, rotate=None, wire=None, ext=None, quoted=None):
        w, replies = self.w, []
        event = dispatched(kind, command, key, actor, room, ext=ext, quoted=quoted)
        wire = wire or WireBot()

        async def post(reply, verify):
            if verify:
                verify()
            replies.append(reply)
            result = await wire.deliver(event, reply, verify)
            self.messages[id(reply)] = dict(wire.keys)
            if send:
                return await send(reply)
            return result

        await service.handle_text(w.fx.actor, command, w.fx.reader, w.engine, None, clock=lambda: w.now,
            send_rendered=post, rotate=rotate, **args(event, bot))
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
        choice = self.messages[id(reply)][key]
        self.assertEqual(choice, next(node.action.data for node in nodes if node.render_data.label == key))
        return choice

    def rows(self, query):
        with self.w.engine.ledger.snapshot() as db:
            return [tuple(row) for row in db.execute(query)]

    def balance(self):
        from taiko_bot.makina.collection import available_sand
        with self.w.engine.ledger.snapshot() as db:
            return available_sand(db, self.w.fx.player)

    async def test_same_words_same_price_original_receipt_only(self):
        savings_more(self.w)
        for kind, a, b, expected, cost in (('group', 223, 241, 'frame_gold', 200),
                                           ('c2c', 231, 251, 'expression_focus', 300)):
            before = self.balance()
            purchases = self.rows('SELECT item_id,price FROM purchase ORDER BY id')
            inventory = set(self.rows('SELECT item_id FROM inventory_entitlement'))
            first = self.pick(await self.ask(f'makina 商品 {a}', kind=kind), '确认兑换')
            self.assertEqual(self.rows('SELECT price FROM purchase_quote'), [(cost,)])
            second = self.pick(await self.ask(f'makina 商品 {b}', kind=kind), '确认兑换')
            self.assertEqual(str(first), 'makina 确认兑换')
            self.assertEqual(first, second)
            self.assertNotEqual(first.reference, second.reference)
            index = second.reference
            self.assertTrue(index.endswith('=='))
            for text, fields in (
                (first, {}), (str(second), {}), (Press(second, index.rstrip('=')), {}),
                (Press('makina 确认分享', index), {}), (Press('makina 兑换 ' + str(b), index), {}),
                (second, dict(ext=['msg_idx=' + index])), (second, dict(ext=['ref_msg_idx=' + index] * 2)),
                (second, dict(ext=['ref_msg_idx=' + index, 'ref_msg_idx=' + first.reference])),
                (second, dict(ext=['ref_msg_idx=' + index, 'msg_idx=' + index])),
                (second, dict(quoted=[dict(message_type=1, msg_idx=first.reference)])),
            ):
                failure = await self.ask(text, kind=kind, **fields)
                self.assertIn('没有执行', failure.text)
                self.assertEqual(self.pick(failure, '重新选商品'), 'makina 商店')
                self.assertEqual(self.balance(), before)
                self.assertEqual(self.rows('SELECT item_id,price FROM purchase ORDER BY id'), purchases)
                self.assertEqual(set(self.rows('SELECT item_id FROM inventory_entitlement')), inventory)
            success = await self.ask(second, kind=kind, key='tap-' + kind, quoted=[
                dict(content='makina 取消兑换', message_type=1, msg_idx=index)])
            self.assertIn('兑换成功', success.text)
            self.assertIsNone(await self.ask(second, kind=kind, key='tap-' + kind))
            self.assertIn('已失效', (await self.ask(second, kind=kind)).text)
            self.assertEqual(self.balance(), before - cost)
            self.assertEqual(self.rows('SELECT item_id,price FROM purchase ORDER BY id'), purchases + [(expected, cost)])
            self.assertEqual(set(self.rows('SELECT item_id FROM inventory_entitlement')), inventory | {(expected,)})

    async def test_no_index_late_ack_collision_and_expiration(self):
        from unittest.mock import patch
        from taiko_bot.runtime.qq_reference import _index
        from taiko_bot.makina import editions
        before = self.rows('SELECT count(*) FROM makina_visit')[0][0]
        for opaque in ('', ' ', 'bad\n'):
            wire = WireBot(index=opaque)
            reply = await self.ask('makina 自主练习', wire=wire)
            self.assertEqual(len(wire.posts), 1)
            self.assertIn('没有执行', (await self.ask(self.pick(reply, '加入第 1 首'))).text)
        self.assertEqual(self.rows('SELECT count(*) FROM makina_visit'), [(before + 3,)])
        late = WireBot()
        original = late.deliver

        async def delayed(*args):
            result = await original(*args)
            self.w.now += visits.LEASE + 1
            return result

        with patch.object(late, 'deliver', delayed):
            page = await self.ask('makina 自主练习', wire=late)
        self.assertIn('已失效', (await self.ask(self.pick(page, '加入第 1 首'))).text)
        for _ in range(2):
            page = await self.ask('makina 自主练习', wire=WireBot(index='collision=='))
        self.assertIn('已失效', (await self.ask(self.pick(page, '加入第 1 首'))).text)
        wire = WireBot()
        page = await self.ask('makina 自主练习', wire=wire)
        key = editions.PREFIX + 'q' + _index(wire.index)
        self.assertIn((key,), self.rows('SELECT name FROM makina_setting'))
        self.w.now += editions.TTL + 1
        self.assertIn('已失效', (await self.ask(self.pick(page, '加入第 1 首'))).text)
        await self.ask('makina')
        await self.ask('makina 自主练习')
        self.assertNotIn((key,), self.rows('SELECT name FROM makina_setting'))
        self.assertFalse(self.rows('SELECT * FROM practice_checklist'))

    async def test_reversed_http_responses_stay_with_each_awaiting_send(self):
        from taiko_bot.runtime.qq_reference import _index
        page = await self.ask('makina 自主练习')
        slow, fast = WireBot(), WireBot()
        ready, release = asyncio.Event(), asyncio.Event()

        async def pause(request):
            ready.set()
            await asyncio.wait_for(release.wait(), timeout=10)
            return await slow.http(request)

        slow.adapter.driver.request = pause
        message = dispatched('group', 'makina 自主练习')
        pending = asyncio.create_task(slow.deliver(message, page, None))
        await asyncio.wait_for(ready.wait(), timeout=10)
        second = await fast.deliver(dispatched('group', 'makina 自主练习'), page, None)
        release.set()
        first = await pending
        self.assertNotEqual(first.reference, second.reference)
        self.assertEqual(first.reference, _index(slow.index))
        self.assertEqual(second.reference, _index(fast.index))

    async def test_proactive_transport_captures_the_successful_post_only(self):
        for kind in ('group', 'c2c'):
            wire = WireBot(reject=True)
            page = await self.ask('makina 自主练习', kind=kind, wire=wire)
            self.assertEqual(len(wire.posts), 1)
            self.assertNotIn('msg_id', wire.posts[0][1])
            click = self.pick(page, '加入第 1 首' if kind == 'group' else '加入第 2 首')
            self.assertIn('加好了', (await self.ask(click, kind=kind)).text)
        self.assertEqual(len(set(self.rows('SELECT chart FROM practice_checklist'))), 2)

    async def test_two_letters_same_position_and_no_unquoted_share(self):
        from taiko_bot.makina.reward_weeks import WEEK
        self.w.now += WEEK
        await self.ask('makina')
        earlier = await self.ask('makina 回信')
        self.w.practice(7, 9, high_score=890000)
        await self.ask('makina 结算')
        self.w.now += WEEK
        await self.ask('makina')
        recent = await self.ask('makina 回信')

        def target(letter):
            command = dict(letter.controls)['加入第 2 首']
            return self.rows('SELECT chart FROM practice_event WHERE id=' + command.split()[-1])[0]
        a, b = target(earlier), target(recent)
        self.assertNotEqual(a, b)
        old = self.pick(earlier, '加入第 2 首')
        new = self.pick(recent, '加入第 2 首')
        self.assertEqual(str(old), 'makina 加入第2首')
        self.assertEqual(str(new), str(old))
        self.assertIn('已失效', (await self.ask(old)).text)
        self.assertFalse(self.rows('SELECT chart FROM practice_checklist'))
        self.assertIn('加好了', (await self.ask(new)).text)
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist'), [b])
        await self.ask(self.pick(recent, '加入第 1 首'))
        self.assertEqual(len(set(self.rows('SELECT chart FROM practice_checklist'))), 2)
        preview = await self.ask('makina 分享 回忆 1')
        for phrase in ('确认分享', '取消分享', '确认清空清单'):
            self.assertIn('没有执行', (await self.ask('makina ' + phrase)).text)
        self.assertFalse(self.rows("SELECT 1 FROM makina_visit WHERE subject='shared'"))
        self.assertEqual(len(self.rows('SELECT chart FROM practice_checklist')), 2)
        await self.ask(self.pick(preview, '确认分享'))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM makina_visit WHERE subject='shared'"), [(1,)])

    async def test_unknown_delivery_scope_legacy_replay_and_same_second_rebuild(self):
        stale = self.pick(await self.ask('makina 自主练习'), '加入第 1 首')
        self.assertEqual(stale, 'makina 加入第1首')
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
        await self.ask(self.pick(await self.ask('makina 清空清单'), '确认清空'))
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
        result = await self.ask(self.pick(top, '置顶第2首'))
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist ORDER BY position'), before[::-1])
        self.assertIn('已失效', (await self.ask(self.pick(remove, '移出第1首'))).text)
        remove = await self.ask(self.pick(result, '选择移出'))
        await self.ask(self.pick(remove, '移出第1首'))
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist'), before[:1])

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
            self.assertNotRegex(ink + fallback['markdown'], '练习册第|编号|信册第')
            self.assertNotIn('加入清单 自主', fallback['markdown'])
            self.assertNotIn('加入清单 自主', ink)
        menu = await self.ask('makina 偏好')
        for key in ('练习方向', '练习强度'):
            options = await self.ask(self.pick(menu, key))
            click = next(self.pick(options, label) for label, cmd in options.keyboard if '已选' not in label and '选择' in cmd)
            self.assertNotIn('失效', (await self.ask(click)).text)
            self.assertIn('失效', (await self.ask(click)).text)

    async def test_rotation_reissues_a_fresh_scoped_confirmation_without_guessing(self):
        from unittest.mock import patch
        seen = []

        async def rotate(grant, claim):
            await asyncio.to_thread(claim)
            seen.append(True)

        for kind in ('group', 'c2c'):
            with self.subTest(kind=kind), patch('taiko_bot.makina.editions.sheet', return_value='original'):
                seen.clear()
                original = await self.ask('makina 偏好', kind=kind)
                button = self.pick(original, '换一批')
                lost = Press(str(button), 'not-the-delivered-index==')
                notice = await self.ask(lost, kind=kind, rotate=rotate, key='lost-'+kind)
                self.assertIn('没有换批', notice.text)
                self.assertIsNone(await self.ask(lost, kind=kind, rotate=rotate, key='lost-'+kind))
                confirm = self.pick(notice, '确认换批')
                self.assertNotEqual(confirm.reference, button.reference)
                self.assertIn('查看当前推荐', dict(notice.keyboard))
                self.assertFalse(seen)
                for invalid in (str(confirm), Press(str(confirm), button.reference),
                                Press(str(confirm), 'unknown==')):
                    failed = await self.ask(invalid, kind=kind, rotate=rotate)
                    self.assertNotIn('确认换批', dict(failed.keyboard))
                    self.assertIn('换批与偏好', dict(failed.keyboard))
                if kind == 'group':
                    await self.ask(confirm, room='other', rotate=rotate)
                with patch('taiko_bot.makina.editions.sheet', return_value='newer'):
                    stale = await self.ask(confirm, kind=kind, rotate=rotate)
                    self.assertIn('换批与偏好', dict(stale.keyboard))
                self.assertFalse(seen)
                self.w.engine = GrowthEngine(self.w.engine.ledger.path)
                await asyncio.gather(*(self.ask(confirm, kind=kind, rotate=rotate) for _ in range(2)))
                self.assertEqual(seen, [True])

    async def test_unquoted_rotation_does_not_act_and_recovery_needs_a_real_ack(self):
        from unittest.mock import patch
        seen = []

        async def rotate(grant, claim):
            await asyncio.to_thread(claim)
            seen.append(True)

        with patch('taiko_bot.makina.editions.sheet', return_value='held'):
            for wire in (WireBot(index=''), WireBot()):
                notice = await self.ask('makina 换一批', kind='c2c', rotate=rotate, wire=wire,
                                        send=(lambda _: asyncio.sleep(0, result=False)) if wire.index else None)
                choice = self.pick(notice, '确认换批')
                await self.ask(choice, kind='c2c', rotate=rotate)
            self.assertFalse(seen)
            malformed = await self.ask('makina 换一批', ext=['ref_msg_idx=a', 'ref_msg_idx=b'], rotate=rotate)
            self.assertNotIn('确认换批', dict(malformed.keyboard))
            self.assertIn('换批与偏好', dict(malformed.keyboard))
        with patch('taiko_bot.makina.editions.sheet', return_value=''):
            empty = await self.ask('makina 换一批', rotate=rotate)
            self.assertNotIn('确认换批', dict(empty.keyboard))
            self.assertIn('推荐歌曲', dict(empty.keyboard).values())
        self.assertFalse(seen)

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
