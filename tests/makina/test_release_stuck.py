"""The same song for weeks. The compact timeline is another view, never a new ledger."""
import asyncio
from copy import deepcopy
import json
import os
import tempfile
import unittest

from experience import iso
from experience_r2c_routes import ACTORS
from experience_r2c_world import Studio, history, prepare
import test_r2c_final_parity as parity
from taiko_bot.makina import progress_index, shared_experience
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.qq import Command, parse
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.voice_book.practice import PRACTICE_WEEKS
from taiko_bot.runtime.player.makina_keyboard import build_keyboard


STAGE = tuple(line.render(dict(play=True, weeks=6)) for line in PRACTICE_WEEKS)


def _stage(text):
    return any(sentence in text for sentence in STAGE)


def _rows(room, query, *args):
    with room.engine.ledger.snapshot() as conn:
        return [tuple(row) for row in conn.execute(query, args)]


def _assets(room):
    return {table: _rows(room, f'SELECT * FROM {table} ORDER BY 1,2')
            for table in ('practice_event', 'reward', 'weekly_reward_opportunity', 'inventory_entitlement',
                          'purchase', 'personal_memory', 'growth_memory')}


def _basis(room, key):
    (value,), = _rows(room, 'SELECT reference FROM makina_visit WHERE request_key=?', key)
    return json.loads(value)['events']


class Timeline(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.root = temp.name

    def test_detail_grammar_preserves_old_page_numbers_and_rejects_arguments(self):
        self.assertEqual(parse('makina 共同经历 3'), Command('共同经历', page=3))
        for suffix, page in (('', 1), (' 2', 2), (' 第3页', 3), (' 999999', 999999)):
            self.assertEqual(parse('真希奈 共同经历 明细' + suffix), Command('共同经历', page=page, preference='明细'))
        for arg in (' 0', ' -1', ' 1 2', ' 1000000', ' @玩家', ' 001', ' #2', ' 1.5'):
            self.assertEqual(parse('makina 共同经历 明细' + arg).page_name, '用法')

    async def test_stuck_steps_three_to_nine_and_old_buttons_keep_every_reference(self):
        actor = next(actor for actor in ACTORS if actor.slug == 'stuck')
        w = await prepare(self.root, actor)
        reply, pages = None, {}
        for step in actor.route:
            command = step.resolve(reply)
            step.apply(w)
            reply = await w.say(command)
            pages[step.title] = reply
            if step.title == '继续原来的谱':
                proof = _basis(w, f'review/{w.serial}')
                self.assertEqual(len(proof), 6)
                weeks = _rows(w, "SELECT DISTINCT reward_week FROM practice_event WHERE id IN (?,?,?,?,?,?) "
                              "AND player=? AND kind='play' AND chart='song:10:course:4' ORDER BY 1",
                              *proof, w.fx.player)
                self.assertEqual(weeks, [(ANCHOR + i * WEEK,) for i in range(6)])
            if step.title == '没有刷新最佳':
                self.assertEqual((w.totals()['slots'], w.totals()['plays']), (1, 7))
                self.assertEqual(reply.text.count('青空快车'), 1)
                self.assertIn('同谱练习 · 本页 3 条记录', reply.text)
                self.assertIn('至少 6 周有记录', reply.text)
                self.assertIn(' · 2 条', reply.text)
                self.assertIn(' · 1 条', reply.text)
                self.assertNotIn('个人最佳', reply.text)
                self.assertEqual(dict(reply.controls)['查看明细'], 'makina 共同经历 明细 1')
                with w.branch():
                    await self.check_pages(w)
        self.assertTrue(_stage(pages['继续原来的谱'].text))
        self.assertEqual(sum(_stage(reply.text) for reply in pages.values()), 1)
        self.assertIn('本周已攒 1/4 点', pages['本周仍有成长'].text)
        self.assertIn('青空快车', pages['最近的回忆'].text)
        self.assertIn('想回来时', pages['聊聊休息'].text)
        self.assertIn('青空快车', pages['下一封周信'].text)

    async def check_pages(self, w):
        before, visible = _assets(w), []
        for number in (1, 2, 3):
            old = await w.reply(f'makina 共同经历 {number}', key=f'old/{number}')
            detail = await w.reply(f'makina 共同经历 明细 {number}', key=f'detail/{number}')
            self.assertIsNotNone(build_keyboard(detail.controls))
            self.assertIsNotNone(build_keyboard(old.controls))
            self.assertEqual(old.screen.companion.records, detail.screen.companion.records)
            references = _basis(w, f'detail/{number}')
            self.assertEqual(references, _basis(w, f'old/{number}'))
            self.assertEqual(detail.text.count('青空快车'), len(references))
            self.assertEqual(len(detail.card.panels), len(references))
            visible.extend(ref[0] for ref in references)
            buttons = dict(detail.controls)
            self.assertEqual(buttons['返回概览'], f'makina 共同经历 {number}')
            if number < 3:
                self.assertEqual(buttons['下一页'], f'makina 共同经历 明细 {number + 1}')
                self.assertEqual(len(old.card.panels), 1)
            if number > 1:
                self.assertEqual(buttons['上一页'], f'makina 共同经历 明细 {number - 1}')
            if number == 1:
                self.assertIn('09:08', detail.text)
                self.assertIn('09:04', detail.text)
        last = await w.say('makina 共同经历 明细 999999')
        self.assertEqual(dict(last.controls)['返回概览'], 'makina 共同经历 3')
        records = _rows(w, "SELECT id FROM practice_event WHERE kind='play' ORDER BY id DESC")
        self.assertEqual(visible, [r[0] for r in records])
        self.assertEqual(_assets(w), before)

    async def test_missing_weeks_failed_send_retry_reopen_and_concurrent_requests(self):
        w = Studio(self.root, '橙')
        await history(w, (0, 1, 3, 5, 6), (13,))
        w.day(49)
        w.play((13,))

        async def timeout(reply, verify):
            verify()
            self.assertTrue(_stage(reply.text))
            self.assertNotIn('连续', reply.screen.companion.reaction)
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            await w.reply('makina 结算', key='six', receive=timeout)
        receipts = "SELECT request_key FROM makina_visit_event WHERE event_key LIKE 'practice-weeks/%'"
        self.assertEqual(_rows(w, receipts), [])
        paid = _assets(w)
        w.engine = GrowthEngine(w.path)
        replies = await asyncio.gather(w.reply('makina 结算', key='six'), w.reply('makina', key='parallel'))
        self.assertEqual(sum(_stage(r.text) for r in replies), 1)
        self.assertEqual(len(_rows(w, receipts)), 1)
        self.assertIsNone(await w.reply('makina 结算', key='six'))
        self.assertFalse(_stage((await w.say('makina')).text))
        self.assertEqual(_assets(w), paid)
        w.play((13,))
        self.assertFalse(_stage((await w.say('makina 结算')).text))
        self.assertEqual(w.totals()['targets'], 0)
        record = await w.say('makina 共同经历')
        self.assertIn('自主练习 · 本页 3 条记录', record.text)
        self.assertNotIn('连续', record.text)
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))

    async def test_no_habit_feedback_and_no_suppression_of_a_breakthrough_after_long_practice(self):
        w = Studio(self.root, '橙')
        await history(w, range(5), (10,), sheet=True)
        w.day(35)
        await w.say('makina 习惯提示 关')
        w.play((10,))
        self.assertFalse(_stage((await w.say('makina 结算')).text))
        await w.say('makina 习惯提示 开')
        w.play((10,), 900_000)
        first = await w.say('makina 结算')
        self.assertFalse(_stage(first.text))
        self.assertIn('898,800 → 900,000', first.text)
        self.assertIn('目标达成', first.text)
        w.play((10,), 940_000, combo=True)
        second = await w.say('makina 结算')
        self.assertFalse(_stage(second.text))
        self.assertIn('金合格', second.text)
        self.assertIn('全连皇冠', second.text)
        page = await w.say('makina 共同经历')
        self.assertNotIn('查看明细', dict(page.controls))
        self.assertEqual(len(page.card.panels), 3)
        self.assertIn('全连皇冠', page.card.panels[0].body)
        self.assertIn('金合格', page.card.panels[0].body)
        self.assertIn('900,000 → 940,000', page.card.panels[0].body)
        self.assertIn('目标达成', page.card.panels[1].body)
        self.assertIn('898,800 → 900,000', page.card.panels[1].body)
        self.assertEqual(w.totals()['slots'], 1)
        for _ in range(2):
            w.play((10,))
            await w.say('makina 结算')
        page = await w.say('makina 共同经历')
        self.assertEqual(len(page.card.panels), 2)
        self.assertIn('本页 2 条记录', page.card.panels[0].label)
        self.assertIn('全连皇冠', page.card.panels[1].body)
        self.assertIn('金合格', page.card.panels[1].body)

    async def test_accounts_on_one_device_and_two_bindings_on_one_account(self):
        w = Studio(self.root, '橙')
        await history(w, range(5), (13,))
        w.day(35)
        original = w.fx.player, w.fx.state.records, deepcopy(w.rows)
        w.fx.player = '20002'
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, 'wahlap', 0)]
        w.publish(w.now - 10)
        await w.say('makina')
        w.play((13,))
        self.assertFalse(_stage((await w.say('makina 结算')).text))
        guest = await w.say('makina 共同经历 明细')
        self.assertEqual(len(guest.card.panels), 1)
        self.assertNotIn('周有记录', guest.text)
        w.fx.player, w.fx.state.records, w.rows = original
        w.play((13,))
        self.assertTrue(_stage((await w.say('makina 结算')).text))
        w.fx.actor = 'qq_official:another_synthetic_user'
        w.fx.state.records.append((3, w.fx.actor, w.fx.player, 1, 1, 'wahlap', 0))
        self.assertNotIn('逆风纸飞机', (await w.say('makina 共同经历 明细')).text)
        self.assertFalse(_stage((await w.say('makina')).text))
        self.assertEqual(_rows(w, "SELECT player FROM makina_visit_event WHERE event_key LIKE 'practice-weeks/%'"),
                         [(original[0],)])

    async def test_display_name_and_star_rating_cannot_join_courses_or_break_a_run(self):
        w = Studio(self.root, '橙')
        target = w.catalog[9]
        target['level_3'] = target['level_4']
        w.catalog[10].update(song_name=target['song_name'], level_4=target['level_4'])
        for leaf in ('song_data.json', 'song_data_raw.json'):
            (w.fx.songs / leaf).write_text(json.dumps(w.catalog), encoding='utf-8')
        other = dict(w.row(10), level=3)
        w.rows.append(other)
        w.publish(w.now - 5)
        await history(w, range(5), (10,))
        w.day(35)
        for number in (10, 11, 10):
            w.play((number,))
            await w.say('makina 结算')
        page = await w.say('makina 共同经历')
        self.assertEqual(page.text.count('青空快车'), 3)
        self.assertEqual(len(set(p.title for p in page.card.panels)), 1)
        for _ in range(2):
            w.now += 240
            other.update(stage_cnt=other['stage_cnt'] + 1, update_datetime=iso(w.now - 20))
            w.publish(w.now - 5)
            self.assertFalse(_stage((await w.say('makina 结算')).text))
        page = await w.say('makina 共同经历')
        self.assertEqual(len(page.card.panels), 2)
        self.assertIn('本页 2 条记录', page.card.panels[0].label)
        self.assertNotEqual(page.card.panels[0].title, page.card.panels[1].title)
        self.assertNotIn('6 周', page.card.panels[0].body)
        self.assertIn('6 周', page.card.panels[1].body)


class Evidence(unittest.TestCase):
    def test_six_charts_reaching_the_threshold_together_get_one_weekly_turn(self):
        c, w = parity.FinalParity.opened(self, rows=6)
        replies = []
        for i in range(6):
            c.sync(1, 2, 3, 4, 5, 6, seconds=WEEK if i else 300)
            replies.append(c.ask())
        replies.extend(c.ask() for _ in range(6))
        self.assertEqual(sum(_stage(text) for text in replies), 1)
        by_chart = "SELECT request_key FROM makina_visit_event WHERE event_key LIKE 'practice-weeks/%'"
        by_week = 'SELECT request_key FROM makina_visit_event WHERE event_key=?'
        self.assertEqual(c.sql(by_chart), c.sql(by_week, f'weekly/{ANCHOR + 5 * WEEK}/practice_weeks'))
        self.assertEqual(len(c.sql(by_chart)), 1)
        self.assertEqual(c.count("kind='play'"), 36)

    def test_dense_play_cannot_hide_the_earlier_weeks_or_trigger_many_remarks(self):
        c, w = parity.FinalParity.opened(self)
        for i in range(5):
            c.sync(1, seconds=WEEK if i else 300)
            c.ask()
        for _ in range(65):
            c.sync(1)
        self.assertFalse(_stage(c.ask()))
        c.sync(1, seconds=WEEK)
        self.assertTrue(_stage(c.ask()))
        self.assertEqual(c.count("kind='play'"), 71)
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 6)
        self.assertFalse(_stage(c.ask()))

    def test_hiroba_uncertain_intervals_are_not_six_weeks_or_exact_days(self):
        c, w = parity.FinalParity.opened(self, source='hiroba')
        for _ in range(6):
            c.sync(1, seconds=WEEK)
            self.assertFalse(_stage(c.ask()))
        self.assertEqual(c.count("kind='play' AND reward_week IS NULL"), 6)
        page = c.ask('makina 共同经历')
        self.assertIn('本页 3 条记录', page)
        self.assertIn('这段时间', page)
        self.assertIn('练习周未确定', page)
        self.assertNotIn('周有记录', page)
        self.assertNotRegex(page, r'\d\d:\d\d')
        for i in range(6):
            if i:
                c.sync(seconds=WEEK)
                c.ask()
            c.sync(1)
            self.assertEqual(_stage(c.ask()), i == 5)
        self.assertIn('至少 6 周有记录', c.ask('makina 共同经历'))

    def test_a_missing_receipt_then_a_late_reset_cannot_supply_a_sixth_week(self):
        c, w = parity.FinalParity.opened(self)

        def latest_button():
            actions = {}

            async def receive(text, verify, *, controls):
                verify()
                actions.update(controls)

            asyncio.run(w.command('makina 自主练习', send=receive))
            return actions['加入第 1 首']

        w.fx.offer([parity.practice.action(1)])
        w.deliver()
        c.ask()
        for i in range(5):
            c.sync(1, seconds=WEEK if i else 300)
            self.assertFalse(_stage(c.ask()))
        old_button = latest_button()
        c.sync(1, stage_cnt=18)
        c.sync(1, seconds=WEEK, stage_cnt=14)
        with parity.interrupted_history(w):
            settled = c.ask()
            self.assertIn('本次入账', settled)
            for page in (settled, c.ask('makina')):
                self.assertFalse(_stage(page))
                self.assertIn('部分练习记录待核实', page)
                self.assertNotRegex(page, r'2027\.02\.01|记下一次练习|新记下了|放进(?:下次|练习)清单')
            self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 1)
            self.assertEqual(c.count("kind='play' AND reward_week IS NOT NULL"), 6)
            paid = c.sql('SELECT id,exp,sand,bond FROM reward ORDER BY id')
            for command in ('makina 共同经历', 'makina 共同经历 明细'):
                page = c.ask(command)
                self.assertIn('记录待核实', page)
                self.assertIn('这张谱至少 5 周有记录', page)
                self.assertNotIn('6 周', page)
                self.assertNotIn('2027.02.01', page)
            self.assertEqual(c.sql('SELECT id,exp,sand,bond FROM reward ORDER BY id'), paid)
            # A second endpoint on the same chart cannot lend the broken
            # sequence an extra week, even though its own parent is present.
            c.sync(1, seconds=WEEK, stage_cnt=15)
            again = c.ask()
            self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 1)
            self.assertIn('部分练习记录待核实', again)
            self.assertNotRegex(again, r'2027\.02\.08|记下一次练习|新记下了|放进(?:下次|练习)清单')
            self.assertFalse(_stage(again))
            self.assertEqual(c.scalar("SELECT COUNT(*) FROM makina_visit_event WHERE event_key LIKE 'practice-weeks/%'"), 0)
            for command in ('makina 共同经历', 'makina 共同经历 明细'):
                page = c.ask(command)
                self.assertEqual(page.count('记录待核实'), 2)
                self.assertIn('这张谱至少 5 周有记录', page)
                self.assertNotRegex(page, r'[67] 周有记录|2027\.02\.(01|08)')
            own = c.ask('makina 自主练习')
            self.assertNotRegex(own, r'2027\.02\.(01|08)')
            self.assertIn('2027.01.25', own)
            self.assertEqual(latest_button(), old_button)
            for number, in c.sql("SELECT id FROM practice_event WHERE kind='play' AND reward_week>=?", ANCHOR + 5 * WEEK):
                self.assertIn('没有找到这一项', c.ask(f'makina 加入清单 自主 {number}'))
            self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_checklist'), 0)
            self.assertIn('合成曲 1', c.ask(old_button))
            self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_checklist'), 1)
            paid = c.sql('SELECT id,exp,sand,bond FROM reward ORDER BY id')
        c.sync()
        self.assertFalse(_stage(c.ask()))
        self.assertGreater(c.count("kind='correction'"), 0)
        self.assertNotIn('记录待核实', c.ask('makina 共同经历 明细'))
        self.assertTrue(set(paid) <= set(c.sql('SELECT id,exp,sand,bond FROM reward ORDER BY id')))
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            moments = shared_experience.recent(conn, grant, w.now, enrich=True)
            self.assertLess(max(item.recorded_weeks for item in moments), 6)
        c.sync(1, seconds=WEEK, stage_cnt=19)
        self.assertFalse(_stage(c.ask()))
        c.sync(1, seconds=WEEK)
        self.assertTrue(_stage(c.ask()))
        c.sync(1, seconds=WEEK)
        self.assertFalse(_stage(c.ask()))
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM makina_visit_event WHERE event_key LIKE 'practice-weeks/%'"), 1)
        parity.audit.ProgressAudit.assert_history(c)
