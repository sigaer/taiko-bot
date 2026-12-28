"""Character interaction, traceability, delivery failure, retry and concurrency boundaries."""
import asyncio
import json
import os
import sqlite3
from string import Formatter
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experience_r2 import Room, DAY
from taiko_bot.makina import voice
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import handle_text, settle_for_sheet
from taiko_bot.runtime.player.makina_keyboard import build_keyboard
from taiko_store.publication import PublicationStore


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = Room(temp.name, **options)
        return self.w

    def sql(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def hits(self):
        return self.sql("SELECT event_key,request_key FROM makina_visit_event ORDER BY 1")

    def passive(self):
        w = self.w
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    async def test_unknown_timeout_and_cancellation_do_not_consume_a_single_point_record(self):
        w = self.room()
        await w.reply('makina', key='home')
        w.practice(10, high_score=898900)
        before = self.hits()
        reactions = []
        async def lost(reply, verify):
            verify()
            reactions.append(reply.screen.companion.reaction)
            self.assertEqual(self.hits(), before)
            raise TimeoutError('not acknowledged')
        with self.assertRaises(TimeoutError):
            await w.reply('makina', key='card', receive=lost)
        self.assertEqual(self.hits(), before)
        async def cancelled(reply, verify):
            raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await w.reply('makina', key='card', receive=cancelled)
        async def not_delivered(reply, verify, **kwargs):
            verify()
            return False
        await handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, not_delivered,
                          request_key='card', clock=lambda: w.now)
        self.assertEqual(self.hits(), before)
        self.assertEqual(self.sql('SELECT count(*) FROM makina_visit'), [(1,)])
        result = await w.reply('makina', key='card')
        self.assertEqual(result.screen.companion.reaction, reactions[0])
        self.assertIn('100 分', reactions[0])
        self.assertTrue(any(key.startswith('pb/') for key, _ in self.hits()))
        self.assertIsNone(await w.reply('makina', key='card'))
        w.engine = GrowthEngine(w.path)
        self.assertIsNone((await w.reply('makina', key='again')).screen.companion.moment)
        self.assertIn('898,800 → 898,900 分', (await w.reply('makina 共同经历')).text)
        self.assertEqual(self.sql("SELECT count(*) FROM makina_visit_event WHERE event_key LIKE 'pb/%'"), [(1,)])

    async def test_post_send_binding_change_rolls_back_and_never_credits_another_player(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=945000)
        before = self.hits()
        async def revoked(reply, verify):
            verify()
            w.fx.state.virtual = True
        with self.assertRaises(NativeReadError):
            await w.reply('makina', key='not-authorized', receive=revoked)
        w.fx.state.virtual = False
        self.assertEqual(self.hits(), before)
        self.assertFalse(self.sql("SELECT 1 FROM makina_visit WHERE request_key='not-authorized'"))
        self.assertIn('个人最佳', (await w.reply('makina')).text)

    async def test_retry_replays_the_unseen_milestone_without_claiming_new_credits_or_no_record(self):
        w = self.room()
        await w.two_gold()
        w.practice(10, high_score=940000)
        async def timeout(reply, verify):
            self.assertIn('本次入账', reply.text)
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            await w.reply('makina 结算', key='lost', receive=timeout)
        rewards = self.sql('SELECT * FROM reward ORDER BY id')
        reply = await w.reply('makina 结算', key='lost')
        self.assertIn('898,800 → 940,000', reply.text)
        self.assertIn('金色三重奏 3/3 · 已获得 +15', reply.text)
        self.assertIn('这次练习已经记下了', reply.text)
        self.assertNotIn('本次入账', reply.text)
        self.assertNotIn('新的游玩记录', reply.text)
        self.assertEqual(rewards, self.sql('SELECT * FROM reward ORDER BY id'))
        self.assertIsNone(await w.reply('makina 结算', key='lost'))

    async def test_onebot_render_failure_uses_the_approved_text_and_only_acks_after_send(self):
        from nonebot.exception import FinishedException
        from taiko_bot.runtime.player import makina
        from taiko_bot.runtime.player.center import helpers

        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=898900)
        sent = []
        before = self.hits()

        async def finish(message, **kwargs):
            self.assertEqual(self.hits(), before)
            sent.append(str(message))
            if len(sent) == 1:
                raise TimeoutError()
            raise FinishedException()

        async def deliver(reply, verify):
            mode = await makina.send_verified(helpers, SimpleNamespace(finish=finish), SimpleNamespace(),
                                               reply.text, verify, controls=reply.controls, image=True, reply=reply)
            self.assertEqual(mode, 'text')

        with patch.object(makina, 'available_font', return_value='/unused'), \
                patch.object(makina, 'render_text_image', side_effect=OSError('no font')):
            with self.assertRaises(makina.DeliveryFailed):
                await w.reply('makina', key='fallback', receive=deliver)
            self.assertEqual(self.hits(), before)
            await w.reply('makina', key='fallback', receive=deliver)
        self.assertEqual(len(sent), 2)
        self.assertIn('个人最佳 898,800 → 898,900 分', sent[-1])
        self.assertIn('makina 挑首歌', sent[-1])
        self.assertIn('挑首歌 → 推荐目标', sent[-1])
        self.assertNotIn('[CQ:image', sent[-1])
        self.assertTrue(any(k.startswith('pb/') and req == 'fallback' for k, req in self.hits()))
        self.assertIsNone(await w.reply('makina', key='fallback'))

    async def test_account_switch_separates_request_key_copy_family_and_event_keys(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=945000)
        await w.reply('makina', key='same')
        guest = '20002'
        store = PublicationStore(w.fx.userdata, guest)
        with store.exclusive():
            current = dict(w.fx.current, _meta=dict(w.fx.current['_meta'], source_account=guest))
            store.commit({'current': json.dumps(current).encode()})
        original = w.fx.state.records
        w.fx.state.records = [(2, w.fx.actor, guest, 1, 1, w.fx.source, 0)]
        other = await w.reply('makina', key='same')
        self.assertIsNone(other.screen.companion.moment)
        self.assertFalse(other.screen.companion.options)
        self.assertIn('履历起点', other.text)
        self.assertIn('还没有可回看', (await w.reply('makina 共同经历')).text)
        self.assertEqual(self.sql("SELECT count(DISTINCT player) FROM makina_visit WHERE request_key='same'"), [(2,)])
        w.fx.state.records = original
        self.assertIsNone(await w.reply('makina', key='same'))
        self.assertIn('个人最佳', (await w.reply('makina 共同经历')).text)

    async def test_only_one_of_two_inflight_deliveries_celebrates_without_a_held_writer(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=940000)
        midway, finish = asyncio.Event(), asyncio.Event()
        async def wait_for_device(reply, verify):
            verify()
            midway.set()
            await asyncio.wait_for(finish.wait(), 5)
        first = asyncio.create_task(w.reply('makina', key='a', receive=wait_for_device))
        await asyncio.wait_for(midway.wait(), 5)
        # A different request can write while the response is in flight.
        with sqlite3.connect(w.path, timeout=.1) as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.rollback()
        second = asyncio.create_task(w.reply('makina', key='b'))
        retry = asyncio.create_task(w.reply('makina', key='a'))
        await asyncio.sleep(.015)
        self.assertFalse(second.done())
        self.assertFalse(self.sql("SELECT 1 FROM makina_visit WHERE request_key IN ('a','b')"))
        finish.set()
        replies = await asyncio.wait_for(asyncio.gather(first, second, retry), 8)
        self.assertEqual(sum('940,000 分' in r.text and '898,800 → 940,000' in r.text for r in replies if r), 1)
        self.assertEqual(sum(r is not None for r in replies), 2)
        self.assertEqual(self.sql("SELECT count(*) FROM makina_visit WHERE request_key IN ('a','b')"), [(2,)])
        self.assertEqual(self.sql("SELECT DISTINCT request_key FROM makina_visit_event WHERE event_key LIKE 'gold/%'"),
                         [('a',)])

    async def test_many_simultaneous_facts_one_spotlight_each_other_records_explicitly_replayable(self):
        w = self.room()
        await w.reply('makina')
        w.practice(8, 10, high_score=945000, full_combo_cnt=1, crown='gold')
        first = await w.reply('makina')
        self.assertIn('全连皇冠', first.screen.companion.moment.result)
        record = await w.reply('makina 共同经历')
        self.assertEqual(len(record.screen.companion.records), 2)
        second = await w.reply('makina')
        self.assertNotEqual(first.screen.companion.moment.chart, second.screen.companion.moment.chart)
        self.assertIsNone((await w.reply('makina')).screen.companion.moment)
        self.assertEqual(len([key for key, _ in self.hits() if key.startswith('pb/')]), 2)
        self.assertEqual(len([key for key, _ in self.hits() if key.startswith('practice/')]), 2)

    async def test_durable_receipt_points_only_to_the_selected_evidence(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=898900)
        await w.reply('makina', key='proof')
        line, reference = self.sql("SELECT copy_id,reference FROM makina_visit WHERE request_key='proof'")[0]
        evidence = json.loads(reference)
        self.assertEqual(voice.INDEX[line].scene, 'tiny_pb')  # 898,800 to 898,900
        self.assertEqual(evidence['publication'], w.fx.publication['commitId'])
        self.assertTrue(evidence['events'])
        for key in evidence['events']:
            self.assertEqual(self.sql('SELECT player,chart FROM practice_event WHERE id=?', key),
                             [(w.fx.player, 'song:10:course:4')])
        self.assertTrue(self.sql('SELECT 1 FROM practice_target WHERE id=?', evidence['target']))
        for private in ('合成曲', w.fx.actor, '898900', '898,900', 'mydon_name', 'high_score'):
            self.assertNotIn(private, reference)
        for table in ('makina_visit', 'makina_visit_event'):
            with sqlite3.connect(w.path) as conn, self.assertRaises(sqlite3.IntegrityError):
                conn.execute(f"DELETE FROM {table}")

    async def test_large_sync_has_no_invisible_tail_or_duplicate_spotlight(self):
        w = self.room(spare=True)
        await w.reply('makina')
        w.play()
        self.passive()
        number, visible = 1, set()
        while True:
            review = await w.reply(f'makina 共同经历 {number}')
            songs = [line.split(' · ')[0] for line in review.text.splitlines() if line.startswith('合成曲 ')]
            self.assertTrue(visible.isdisjoint(songs))
            visible.update(songs)
            if '下一页' not in dict(review.controls):
                break
            number += 1
            self.assertLessEqual(number, 5)
        self.assertEqual(len(visible), 14)
        replies = [(await w.reply('makina')).screen.companion for _ in visible]
        self.assertEqual({reply.moment.chart.name for reply in replies}, visible)
        self.assertGreaterEqual(len({reply.reaction for reply in replies}), 8)
        self.assertIsNone((await w.reply('makina')).screen.companion.moment)

    async def test_page_receipt_names_only_the_rows_actually_visible(self):
        w = self.room(spare=True)
        await w.reply('makina')
        for page, key in (('适用目标', 'targets'), ('共同经历', 'events')):
            if key == 'events':
                w.play()
            for number in (1, 2, 99):
                request = f'{key}-{number}'
                reply = await w.reply(f'makina {page} {number}', key=request)
                raw, = self.sql('SELECT reference FROM makina_visit WHERE request_key=?', request)[0]
                references = json.loads(raw)[key]
                self.assertGreaterEqual(len(references), 1)
                self.assertLessEqual(len(references), 3)
                charts = set()
                for reference in references:
                    if key == 'targets':
                        rows = self.sql("SELECT json_extract(spec,'$.chart') FROM practice_target WHERE id=?", reference)
                    else:
                        rows = self.sql('SELECT chart FROM practice_event WHERE id=?', reference[0])
                    chart = rows[0][0]
                    name = f"合成曲 {chart.split(':')[1]} ·"
                    charts.add(name)
                    self.assertIn(name, reply.text)
                self.assertEqual(len(charts), reply.text.count('合成曲 '))

    async def test_older_unseen_experience_is_recalled_only_once_and_can_still_be_requested(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=940000)
        self.passive()
        w.now += 8 * DAY
        recap = await w.reply('makina', key='recall')
        self.assertIn('898,800 → 940,000', recap.text)
        self.assertTrue(any(k.startswith('pb/') and req == 'recall' for k, req in self.hits()))
        self.assertIsNone((await w.reply('makina')).screen.companion.moment)
        self.assertIn('898,800 → 940,000', (await w.reply('makina 共同经历')).text)

    async def test_failed_write_is_atomic_and_independent_of_the_earned_reward(self):
        w = self.room()
        await w.reply('makina')
        w.practice(10, high_score=940000)
        with sqlite3.connect(w.path) as conn:
            conn.execute("""CREATE TRIGGER fail_visit BEFORE INSERT ON makina_visit_event
                            BEGIN SELECT RAISE(ABORT, 'synthetic receipt fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            await w.reply('makina', key='send1')
        before = self.sql('SELECT * FROM reward')
        self.assertTrue(before)
        self.assertFalse(self.sql("SELECT 1 FROM makina_visit WHERE request_key='send1'"))
        with sqlite3.connect(w.path) as conn:
            conn.execute('DROP TRIGGER fail_visit')
        self.assertIn('898,800 → 940,000', (await w.reply('makina', key='send2')).text)
        self.assertEqual(before, self.sql('SELECT * FROM reward'))

    async def test_wording_rotates_only_on_delivery_and_every_chat_path_is_reachable(self):
        w = self.room(delivered=False)
        await w.reply('makina')
        replies = [await w.reply('makina') for _ in range(8)]
        self.assertEqual(len({r.screen.companion.reaction for r in replies}), 8)
        w = self.room()
        chat = await w.reply('makina 聊聊')
        self.assertIn('我在听呢', chat.text)
        for topic in ('热身', '回忆', '休息'):
            cmd = 'makina 聊聊 ' + topic
            self.assertIn(cmd, dict(chat.controls).values())
            result = await w.reply(cmd)
            self.assertEqual(result.screen.companion.topic, topic)
            if topic == '热身':
                self.assertEqual(result.screen.companion.options[0].level, '轻松')
            else:
                self.assertFalse(result.screen.companion.options)
                self.assertNotIn('还差', result.text)
        w.practice(10, high_score=898900)
        recap = await w.reply('makina 聊聊 回忆')
        self.assertIn('个人最佳', recap.text)
        # Inviting an explicit replay doesn't acknowledge the automatic celebration.
        self.assertIn('个人最佳', (await w.reply('makina')).text)
        for text in ('makina', 'makina 适用目标', 'makina 共同经历', 'makina 聊聊', 'makina 结算'):
            result = await w.reply(text)
            self.assertLessEqual(len(result.controls), 10)
            self.assertTrue(build_keyboard(result.controls))
            for _, command in result.controls:
                parsed = parse(command)
                if parsed is None:
                    # These existing player routes live outside the Makina matcher.
                    self.assertIn(command, {'taikoupdate', '更新hiroba', '推荐歌曲'})
                else:
                    self.assertNotEqual(parsed.page_name, '用法')

    async def test_return_requires_an_acknowledged_interval_and_a_continuable_old_goal(self):
        w = self.room()
        self.passive()
        w.now += 29*DAY
        self.assertNotIn('上次打开', (await w.reply('makina')).text)
        w.now += 27*DAY
        self.assertNotIn('上次打开', (await w.reply('makina')).text)
        w.now += 28*DAY
        returning = await w.reply('makina')
        self.assertIn('距上次打开 28 天', returning.text)
        self.assertRegex(returning.text, '欢迎回来|回来啦')
        self.assertNotIn('没练', returning.text)
        self.assertNotIn('上次打开', (await w.reply('makina')).text)
        w = self.room(delivered=False)
        await w.reply('makina')
        w.now += 40*DAY
        self.assertNotIn('上次打开', (await w.reply('makina')).text)

    async def test_unidentified_delivery_breaks_a_gap_without_becoming_an_identified_visit(self):
        w = self.room()
        await w.reply('makina', key='first')
        w.now += 32 * DAY
        await w.reply('makina 适用目标', key='')
        w.now += DAY
        self.assertNotIn('距上次打开', (await w.reply('makina', key='later')).text)
        self.assertEqual(self.sql('SELECT kind,count(*) FROM makina_visit GROUP BY kind ORDER BY kind'),
                         [('unidentified', 1), ('visit', 2)])

    async def test_first_observed_anniversary_is_not_the_number_of_active_days(self):
        w = self.room()
        await w.reply('makina')
        w.now += 365 * DAY
        reply = await w.reply('makina')
        self.assertIn('距最早一次访问记录 1 周年', reply.text)
        self.assertNotIn('练了 365 天', reply.text)
        # The celebration is said once; the letter itself stays on the page until it is opened.
        self.assertNotIn('1 周年', (await w.reply('makina')).text)

    async def test_completed_long_goal_has_elapsed_lower_bound_not_a_claim_about_days_played(self):
        w = self.room()
        await w.reply('makina')
        w.now += 38*DAY
        w.practice(8, full_combo_cnt=1, crown='gold')
        message = await w.reply('makina 结算')
        self.assertIn('全连皇冠', message.text)
        self.assertIn('至少隔了 38 天', message.text)
        self.assertNotIn('练了 38 天', message.text)
        self.assertNotRegex(message.text, '欢迎回来|回来啦')

    async def test_ordinary_visit_is_not_a_claim_about_login_or_sentiment(self):
        for item in voice.BOOK:
            self.assertGreaterEqual(item.minimum, 1)
            self.assertLessEqual(item.maximum, 10)
            self.assertLessEqual(item.minimum, item.maximum)
            self.assertGreater(item.cooldown, 0)
            self.assertEqual(len(voice.INDEX), len(voice.BOOK))
            for _, name, *_ in Formatter().parse(item.text):
                if name:
                    self.assertIn(name, (*item.required, *item.optional))
            if item.required:
                self.assertEqual(item.say({}), item.fallback)
            self.assertLessEqual(len(item.say(dict.fromkeys(item.required, 100))), item.length)
            check_visible(item.text + item.fallback)
        self.assertNotIn('老搭档', voice.choose('ordinary', {}, 1, 1000000, ()).text)
        self.assertEqual(voice.choose('ordinary', {}, 8, 1000000, ()).minimum, 7)
