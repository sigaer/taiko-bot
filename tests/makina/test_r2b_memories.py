"""R2.2 keepsakes over the real delivery, settlement, page and share boundaries. Synthetic accounts only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from taiko_bot.makina import keepsakes, memories, sharing, voice
from taiko_bot.makina.memory_projection import ENTRIES, when
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_bot.makina.service import handle_text, settle_for_sheet
from taiko_store.publication import PublicationStore

DAY = 86400
NAME = '绝密昵称甲乙'


def stamp(local):
    return int(datetime.fromisoformat(local + '+08:00').timestamp())


class Keepsakes(unittest.TestCase):
    def world(self, **kwargs):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name, **kwargs)
        self.start = self.w.now
        self.settle()
        return self.w

    def settle(self):
        w = self.w
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def advance(self, when, *, deliver=False):
        w = self.w
        w.now = when
        w.publish(when - 5)
        if deliver:
            w.fx.offer(World.pool())
            w.deliver()
        self.settle()

    def play(self, score, *, song=2, at=None, delay=20, delta=1, clock=True, settle=True, **extra):
        w = self.w
        at = at or w.now + 100
        w.now = at + delay
        row = w.rows[song - 1]
        row.update(stage_cnt=row['stage_cnt'] + delta, high_score=score, update_datetime=iso(at) if clock else None, **extra)
        w.publish(w.now - 5)
        if settle:
            self.settle()

    def reply(self, text):
        w, replies = self.w, []

        async def send(reply, verify):
            if verify:
                verify()
            replies.append(reply)

        async def plain(text, verify=None, **_):
            self.fail('feature pages always answer with a reply')

        asyncio.run(handle_text(w.fx.actor, text, w.fx.reader, w.engine, plain, send_rendered=send, clock=lambda: w.now))
        reply, = replies
        self.assertLessEqual(len(reply.controls), 10)
        self.assertEqual(len(reply.controls), len(set(reply.controls)))
        for _, command in reply.controls:
            if command.startswith('makina') and command not in ('makina 季度', 'makina 周年', 'makina 回信'):
                self.assertNotEqual(parse(command).page_name, '用法', command)
        return reply

    def cards(self):
        with self.w.engine.ledger.snapshot() as conn:
            return {m.number: m for m in keepsakes.latest(conn, self.w.fx.player, 9999)}

    def only(self, kind):
        card, = [m for m in self.cards().values() if m.kind == kind]
        return card

    def album(self):
        with self.w.engine.ledger.snapshot() as conn:
            return {row[0]: tuple(row) for row in memories.album(conn, self.w.fx.player)}

    def draw(self, reply, slug):
        strings, spy = [], Canvas.render
        def render(canvas, *args, **kwargs):
            strings.extend(canvas.strings)
            return spy(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', render):
            image = render_text_image(reply, available_font('/unused'))
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'keepsakes'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / (slug + '.png')).write_bytes(image.getvalue())
        controls = '\n'.join(f'  {label} → {command}' for label, command in reply.controls)
        (directory / (slug + '.txt')).write_text(reply.text + '\n\n按钮\n' + controls + '\n', encoding='utf-8')
        return '\n'.join(strings)


class Derivation(Keepsakes):
    def test_scores_from_before_makina_make_no_memories(self):
        self.world(delivered=False, veteran=True)
        self.w.play()
        self.settle()
        self.assertFalse(self.cards())
        reply = self.reply('makina 个人回忆')
        self.assertIn('第一张，等下一次练习', reply.text)
        self.assertIn('makina 履历', reply.text)
        self.draw(reply, 'list-empty')

    def test_first_practice_goal_and_gold_share_one_card_and_repeat_settlement_changes_nothing(self):
        self.world()
        self.play(945000)
        card = self.only('first')
        self.assertEqual((card.number, card.revision, card.occurred_at), (1, 1, self.w.now - 20))
        self.assertLessEqual({'first_practice', 'first_goal', 'first_gold', 'goal', 'gold', 'pb'}, set(card.detail['tags']))
        self.assertEqual((card.detail['start_score'], card.detail['aim'], card.detail['after']), (820000, 900000, 945000))
        for _ in range(2):
            self.settle()
        self.w.now += 8 * DAY
        self.settle()
        self.assertEqual(self.cards(), {1: card})

    def tagged(self, name):
        return [m for m in self.cards().values() if 'first_' + name in m.detail['tags']]

    def test_a_late_earlier_play_takes_the_first_page_over(self):
        self.world()
        self.play(945000, at=self.start + 5 * DAY)
        old = self.only('first')
        self.play(945000, song=10, at=self.start + DAY, delay=6 * DAY)
        now = self.cards()[old.number]
        self.assertEqual((now.key, now.occurred_at, now.favorite_at), (old.key, old.occurred_at, old.favorite_at))
        self.assertGreater(now.revision, old.revision)
        self.assertNotIn(now.kind, ('first', 'play'))
        for name in ('practice', 'goal', 'gold'):
            self.assertEqual([m.chart for m in self.tagged(name)], ['song:10:course:4'], name)
        self.assertNotIn('第一', self.reply(f'makina 回忆卡 {old.number}').text)
        settled = self.cards()
        self.play(945100, at=self.w.now + DAY)
        self.assertEqual(self.tagged('practice')[0], settled[self.tagged('practice')[0].number])

    def rebuild(self):
        with self.w.engine.ledger.transaction() as conn:
            conn.execute('DELETE FROM personal_memory')
            conn.execute("DELETE FROM makina_setting WHERE name='memories.progress'")
        self.play(946000, song=12, at=self.w.now + DAY)

    def test_a_first_that_left_the_shelf_is_not_replaced_by_the_second(self):
        self.world()
        self.play(945000)
        self.play(945000, song=10, at=self.w.now + DAY)
        self.w.fx.set_offered(2, False)
        self.rebuild()
        self.assertTrue(self.cards())
        self.assertFalse([m for name in ('practice', 'goal', 'gold') for m in self.tagged(name)])
        self.w.fx.set_offered(2, True)
        self.play(946100, song=12, at=self.w.now + DAY)
        self.assertEqual([m.chart for m in self.tagged('practice')], ['song:2:course:4'])

    def test_a_new_binding_cannot_make_a_later_play_the_first(self):
        w = self.world()
        self.play(945000)
        kept = self.only('first')
        w.fx.state.records = [(9, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        self.play(945000, song=10, at=w.now + DAY)
        self.play(945500, song=10, at=w.now + DAY)
        self.assertEqual(self.tagged('practice'), [kept])
        self.rebuild()
        self.assertFalse(self.tagged('practice'))

    def test_two_goals_in_one_interval_have_no_first(self):
        self.world(source='hiroba')
        self.advance(self.start + 31 * DAY)
        row = self.w.rows[9]
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=945000)
        self.play(945000, at=self.w.now + 2 * DAY)
        self.assertFalse(self.tagged('goal'))
        self.assertEqual(len(self.tagged('practice')), 1)

    def test_repeated_progress_then_the_goal_then_gold_stay_one_numbered_card(self):
        self.world()
        self.play(820100, song=10)
        self.play(821000)
        self.play(850000)
        number = self.only('approach').number
        self.assertEqual(self.only('approach').detail['steps'], 2)
        self.play(880000)
        closer = self.only('approach')
        self.assertEqual((closer.number, closer.detail['gap']), (number, 20000))
        self.play(905000)
        passed = self.cards()[number]
        at = passed.occurred_at
        self.assertEqual(passed.kind, 'goal')
        self.assertIn('同一目标至少', self.reply(f'makina 回忆卡 {number}').text)
        self.play(945000)
        gold = self.cards()[number]
        self.assertEqual((gold.kind, gold.occurred_at, gold.detail['gold_at']), ('gold', at, self.w.now - 20))
        self.assertGreater(gold.revision, passed.revision)
        self.assertIn('后来升为金合格', self.reply(f'makina 回忆卡 {number}').text)
        self.assertEqual(sum(m.key == gold.key for m in self.cards().values()), 1)

    def test_long_goal_states_both_ends(self):
        self.world()
        at = self.start + 38 * DAY
        self.play(910000, at=at)
        card = self.cards()[1]
        self.assertEqual((card.detail['days'], card.occurred_at), (38, at))
        text = self.reply('makina 回忆卡 1').text
        self.assertIn('至少隔了 38 天', text)
        self.assertIn('2026.12.01 收到目标 · 当时最佳 820,000 分', text)
        self.assertIn('2027.01.08', text)

    def test_a_goal_met_on_a_later_visit_is_only_long_after_an_earlier_try(self):
        self.world()
        self.play(945000)
        self.play(850000, song=10, at=self.start + 2 * DAY)
        self.play(945000, song=12, at=self.start + 40 * DAY)  # never tried in between
        self.play(945000, song=10, at=self.start + 41 * DAY)
        kinds = {m.chart: m for _, m in sorted(self.cards().items()) if m.kind != 'day'}  # the newest card of a chart
        self.assertEqual(kinds['song:10:course:4'].kind, 'long')
        plain = kinds['song:12:course:4']
        self.assertNotIn('long', (plain.kind, *plain.detail['tags']))
        self.assertGreaterEqual(plain.detail['days'], 30)
        self.assertIn('至少隔了', self.reply(f'makina 回忆卡 {plain.number}').text)

    def test_half_a_year_is_long_without_another_try(self):
        self.world()
        self.play(945000)
        self.play(945000, song=12, at=self.start + 200 * DAY)
        self.assertIn('long', {m.kind for m in self.cards().values()})

    def test_quotes_and_titles_do_not_repeat_nearby(self):
        self.world()
        with self.w.engine.ledger.transaction() as conn:
            album = keepsakes._Album(conn, type('Grant', (), dict(player_id=self.w.fx.player))(), self.w.now, 10)
            album.rows[''] = []
            for i in range(120):
                kind = ('goal', 'gold', 'pb', 'combo')[i % 4]
                album.insert(f'x/{i}', kind, '', (self.w.now + i, None, None), dict(
                    tags=[kind], before=820000, after=850000 + i * 10, level='easy'), self.w.now + i)
        cards = [self.cards()[i] for i in range(1, 121)]
        lines = [m.detail['line'] for m in cards]
        for once in voice.ONCE:
            self.assertEqual(lines.count(once), 1)
        for i, line in enumerate(lines):
            self.assertNotIn(line, lines[max(0, i - keepsakes.QUIET_FOR):i])
        titles = [keepsakes.title(m) for m in cards]
        for i in range(0, 120, 4):
            self.assertEqual(len(set(titles[i:i + 4])), 4)

    def test_hundred_points_stay_in_the_history_and_add_up_on_one_song_card(self):
        self.world()
        self.play(945000, song=10)
        for score in (910000, 910100, 910200, 910300):
            self.play(score)
        song = self.only('song')
        self.assertEqual((song.detail['after'], song.key), (910300, 'song/song:2:course:4'))
        self.assertGreaterEqual(song.detail['steps'], 3)
        before = len(self.cards())
        self.assertIn('910,200 → 910,300', self.reply('makina 共同经历').text)
        self.play(910400)
        self.assertEqual(len(self.cards()), before)
        self.assertEqual(self.only('song').number, song.number)
        self.assertEqual(self.only('song').detail['after'], 910400)

    def test_crowns_debut_and_all_perfect(self):
        self.world()
        self.play(945000)
        self.play(860000, song=8, full_combo_cnt=1)
        self.play(1000000, song=19, best_score_rank=8, clear_cnt=1, full_combo_cnt=1, dondaful_combo_cnt=1)
        self.assertEqual(self.only('combo').detail['crown'], 'full_combo')
        perfect = self.only('perfect')
        self.assertLessEqual({'debut', 'first_play'}, set(perfect.detail['tags']))
        text = self.reply(f'makina 回忆卡 {perfect.number}').text
        self.assertIn('全良皇冠', text)
        self.assertNotIn('此前最佳', text)

    def test_reunion_needs_the_nearest_known_play_to_be_half_a_year_away(self):
        self.world()
        self.play(820100, at=stamp('2026-12-02T12:00:00'))
        self.play(820200, at=stamp('2027-05-30T12:00:00'))
        self.play(820300, at=stamp('2027-06-05T12:00:00'))
        self.assertFalse([m for m in self.cards().values() if m.kind == 'reunion'])
        self.play(820300, at=stamp('2027-12-06T12:00:00'))
        card = self.only('reunion')
        self.assertEqual(card.detail['months'], 6)
        text = self.reply(f'makina 回忆卡 {card.number}').text
        self.assertIn('上一次记录 · 2027.06.05', text)
        self.assertIn('两次记录至少隔了 6 个月', text)
        self.assertIn('reunion', self.album())

    def test_weeks_with_the_same_song_and_known_practice_days(self):
        self.world()
        for week in range(5):
            self.play(820000, at=self.start + week * WEEK + DAY)
        song = self.only('song')
        self.assertEqual(song.detail['weeks'], 4)
        self.assertIn('至少 4 周有练习记录', self.reply(f'makina 回忆卡 {song.number}').text)
        self.assertIn('familiar', self.album())
        self.assertNotIn('days10', self.album())
        for day in range(6):
            self.play(820000, at=self.start + 5 * WEEK + day * DAY)
        self.assertEqual(self.album()['days10'][1:], (None, '', f"day/{memories.midnight(datetime.fromtimestamp(self.start + 5 * WEEK + 4 * DAY, keepsakes.SHANGHAI).date())}"))

    def test_days_since_meeting_and_days_practised_are_two_statements(self):
        self.world()
        self.play(945000, at=stamp('2026-12-02T12:00:00'))
        self.advance(stamp('2027-12-02T09:00:00'))
        days = [m for m in self.cards().values() if m.kind == 'day']
        self.assertEqual({m.key for m in days}, {'met/30', 'met/100', 'year/1'})
        year = next(m for m in days if m.key == 'year/1')
        self.assertEqual(year.occurred_at, stamp('2027-12-01T00:00:00'))
        text = self.reply(f'makina 回忆卡 {year.number}').text
        self.assertIn('2026.12.01 · 真希奈开始记录', text)
        self.assertIn('至少记下 1 个能确认日期的练习日、1 张谱面', text)
        self.assertEqual({'met30', 'met100', 'year1'}, set(self.album()) & {'met30', 'met100', 'year1', 'year2'})
        self.settle()
        self.assertEqual(len([m for m in self.cards().values() if m.kind == 'day']), 3)

    def test_missing_dates_are_said_plainly_and_never_become_an_anniversary(self):
        self.world()
        self.play(945000, clock=False)
        card, = self.cards().values()
        self.assertIsNone(card.occurred_at)
        self.assertIn('日期没有完整记录', self.reply(f'makina 回忆卡 {card.number}').text)
        with self.w.engine.ledger.snapshot() as conn:
            self.assertFalse(keepsakes.on_this_day(conn, self.w.fx.player, self.w.now + 366 * DAY))
            self.assertFalse(keepsakes.representative(conn, self.w.fx.player, 0, self.w.now + DAY))

    def test_on_this_day_uses_the_play_date_in_shanghai(self):
        self.world()
        self.play(945000, at=stamp('2026-12-05T00:10:00'), delay=3 * DAY)
        self.advance(stamp('2027-12-05T23:00:00'))
        reply = self.reply('makina 个人回忆')
        self.assertIn('去年的今天', reply.text)
        self.assertIn('去年的今天', str(self.reply('makina').screen.hints))
        self.advance(stamp('2027-12-08T10:00:00'))
        self.assertNotIn('的今天', self.reply('makina 个人回忆').text)

    def test_late_evidence_dates_the_same_card(self):
        self.world()
        self.play(910000, settle=False)
        first = self.w.now - 20
        self.play(910000, settle=False)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.settle()
        before, = self.cards().values()
        self.assertIsNone(before.occurred_at)
        rewards = self.rewards()
        self.advance(self.w.now + 120)
        after = self.cards()[before.number]
        self.assertEqual((after.key, after.number, after.occurred_at), (before.key, before.number, first))
        self.assertGreater(after.revision, before.revision)
        self.assertEqual([m.key for m in self.cards().values()].count(before.key), 1)
        self.assertEqual(len([m for m in self.cards().values() if m.chart == before.chart and m.kind != 'song']), 1)
        self.advance(self.w.now + 120)
        self.assertEqual(self.cards()[before.number], after)
        self.assertTrue(set(rewards) <= set(self.rewards()))
        with self.w.engine.ledger.snapshot() as conn:
            self.assertFalse(conn.execute("SELECT 1 FROM reward WHERE reference LIKE '%memory%'").fetchone())

    def rewards(self):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute('SELECT * FROM reward ORDER BY id')]

    def test_a_busy_week_keeps_a_few_cards_and_the_announcement_is_one_line(self):
        self.world(spare=True)
        self.w.play()
        reply = self.reply('makina 结算')
        found = self.cards()
        quota = [m for m in found.values() if m.kind in keepsakes.QUOTA]
        self.assertLessEqual(len(quota), keepsakes.RARE)
        self.assertGreater(len(found), 1)
        self.assertEqual(reply.text.count('个人回忆 · 新收下'), 1)
        self.assertIn(f'新收下 {len(found)} 张', reply.text)
        self.assertNotIn('新收下', self.reply('makina 结算').text)
        for score in range(970100, 971000, 100):
            self.play(score, song=(score // 100) % 9 + 1)
        week = week_start(self.w.now)
        quota = [m for m in self.cards().values() if m.kind in keepsakes.QUOTA and week <= m.sort_at < week + WEEK]
        self.assertLessEqual(len(quota), keepsakes.RARE)

    def test_a_veteran_is_caught_up_in_bounded_slices_without_news(self):
        self.world()
        self.w.play()
        self.settle()
        for i in range(12):
            self.play(970000 + 2000 * (i + 1), song=i % 9 + 1, at=self.w.now + 4 * DAY)
        expected = {m.key for m in self.cards().values()}
        with self.w.engine.ledger.transaction() as conn:
            conn.execute('DELETE FROM personal_memory')
            conn.execute('DELETE FROM makina_setting')
        with patch.object(keepsakes, 'BATCH', 16), patch.object(keepsakes, 'CHARTS', 4):
            self.w.now += 8 * DAY
            self.w.publish(self.w.now - 5)
            reply = self.reply('makina 个人回忆')
            self.assertNotIn('新收下', reply.text)
            self.assertIn('更早的共同记录还在整理', reply.text)
            self.assertIn(('继续整理', 'makina 整理回忆'), reply.controls)
            with self.w.engine.ledger.snapshot() as conn:
                through = keepsakes._load(conn, self.w.fx.player)['back']
            for _ in range(12):
                if '还在整理' not in self.reply('makina 整理回忆').text:
                    break
                with self.w.engine.ledger.snapshot() as conn:
                    back = keepsakes._load(conn, self.w.fx.player)['back']
                self.assertLess(back, through)
                through = back
            else:
                self.fail('catch-up never finished')
        found = {m.key for m in self.cards().values()}
        self.assertTrue({m.key for m in self.cards().values() if m.kind == 'first'} <= expected)
        self.assertGreaterEqual(len(found & expected), len(expected) // 2)
        self.assertEqual(len({m.number for m in self.cards().values()}), len(found))
        self.assertIn('翻过一遍了', self.reply('makina 整理回忆').text)


    def test_settlement_cost_does_not_grow_with_the_history(self):
        self.world()
        costs, settle = [], keepsakes.settle

        def counted(conn, *args):
            seen = []
            conn.set_trace_callback(seen.append)
            try:
                return settle(conn, *args)
            finally:
                conn.set_trace_callback(None)
                costs.append(len(seen))

        with patch.object(keepsakes, 'settle', counted):
            for i in range(60):
                self.play(820000 + 500 * i, song=(2, 10, 12)[i % 3], at=self.w.now + 5 * DAY)
            busy = costs[:]
            costs.clear()
            for _ in range(2):
                self.settle()
        self.assertEqual(costs, [])  # nothing new, nothing to derive
        self.assertLessEqual(max(busy[-10:]), max(busy[5:15]) + 10)

    def test_hiroba_cards_keep_an_interval_and_never_a_date(self):
        self.world(source='hiroba')
        self.advance(self.start + 31 * DAY)
        self.play(945000, at=self.w.now + 2 * DAY)
        card = next(m for m in self.cards().values() if m.chart)
        self.assertIsNone(card.occurred_at)
        self.assertEqual(card.kind, 'first')
        self.assertIn('这段时间 · ', self.reply(f'makina 回忆卡 {card.number}').text)

    def test_the_voice_line_is_chosen_once_and_missing_scenes_fall_back(self):
        lines = tuple(voice.Line(f't.memory.{key}', 'memory_card', text, need) for key, text, need in (
            ('days', '隔了 {days} 天呢。', ('days',)), ('any', '收好啦。', ())))
        others = tuple(line for line in voice.BOOK if line.scene != 'memory_card')
        with (patch.object(voice, 'BOOK', (*others, *lines)), patch.dict(voice.INDEX, {l.id: l for l in lines}),
              patch.dict(voice.SCENES, memory_card=list(lines))):
            self.world()
            self.play(945000)
            text = self.reply('makina 回忆卡 1').text
            self.assertIn('收好啦。', text)
            self.w.now += 3 * DAY
            self.assertEqual(self.reply('makina 回忆卡 1').text, text)
        with patch.object(voice, 'BOOK', others), patch.dict(voice.SCENES, memory_card=[]):
            self.assertIn(keepsakes.LINES['first'], self.reply('makina 回忆卡 1').text)

    def test_a_chart_off_the_shelf_loses_its_name_not_its_card(self):
        self.world()
        self.play(945000)
        self.w.fx.set_offered(2, False)
        text = self.reply('makina 回忆卡 1').text
        self.assertNotIn('合成曲 2', text)
        self.assertIn('暂时不在曲库里', text)


class Album(Keepsakes):
    def test_original_numbers_and_every_new_page_is_distinct(self):
        original = dict(practice=1, score=2, specialist=3, fc=4, df=5, explore10=6, explore30=7, explore100=8, week=9,
                        achievement=10, purchase=11, equip=12)
        self.assertEqual({key: ENTRIES[key][0] for key in original}, original)
        self.assertEqual(sorted(row[0] for row in ENTRIES.values()), list(range(1, 47)))
        self.assertEqual(len({row[1] for row in ENTRIES.values()}), 46)
        self.assertEqual(when(None, 'week/1795968000'), '2026-11-30 起的那一周')
        self.assertEqual(when(None, 'day/1795968000'), '2026-11-30')

    def test_goal_reward_and_crown_pages_open_once(self):
        self.world(spare=True)
        self.w.play()
        self.settle()
        album = self.album()
        self.assertLessEqual({'goal', 'gold', 'gold10', 'fc10', 'stretch'}, set(album))
        self.assertEqual(album['goal'][1], self.w.now - 20)
        self.w.now += WEEK
        self.settle()
        self.assertEqual({k: v for k, v in self.album().items() if k in album}, album)

    def test_weekly_level_and_bond_pages_state_only_known_moments(self):
        self.world()
        week = week_start(self.w.now)
        with self.w.engine.ledger.transaction() as conn:
            player = self.w.fx.player
            def reward(kind, name, tier=None, exp=0, bond=0, at=1):
                conn.execute('INSERT INTO reward(player,week,kind,entitlement,tier,exp,sand,bond,at,reason,reference,'
                             "rule_version,normalization_version) VALUES(?,?,?,?,?,?,0,?,?,'','{}','','')",
                             (player, week, kind, name, tier, exp, bond, at))
            for name in ('three_levels', 'three_golds', 'two_weeks'):
                reward('WeeklyExtra', 'continuous/weekly/' + name)
            reward('WeeklyTier', 'tier/5', tier=5)
            reward('Seed', 'a', exp=5000)
            reward('Seed', 'b', exp=5000, bond=200, at=self.w.now)
            counts = dict(makina_level=30, bond_level=10)
            added = memories.nodes(conn, player, counts, self.w.now, self.w.engine.rules)
            self.assertLessEqual({'three_levels', 'three_golds', 'two_weeks', 'full_week', 'level10', 'level20', 'level30',
                                  'bond3', 'bond5', 'bond10'}, set(added))
            rows = {row[0]: tuple(row) for row in memories.album(conn, player)}
            self.assertEqual(rows['full_week'][3], f'week/{week}')
            self.assertEqual((rows['level10'][1], rows['level10'][3]), (None, ''))
            self.assertEqual((rows['level30'][3], rows['bond10'][3]), (f'day/{self.w.now}',) * 2)
            self.assertFalse(memories.nodes(conn, player, counts, self.w.now, self.w.engine.rules))

    def test_letter_season_checklist_wear_pages(self):
        self.world()
        player, now = self.w.fx.player, self.w.now
        with self.w.engine.ledger.transaction() as conn:
            for kind in ('week', 'season'):
                conn.execute('INSERT INTO makina_review(player,kind,start_at,end_at,basis,payload,created_at,updated_at) '
                             "VALUES(?,?,1,2,'','{}',?,?)", (player, kind, now, now))
            for i, song in enumerate((2, 10)):
                conn.execute('INSERT INTO practice_checklist(player,chart,position,role,origin,added_at) '
                             "VALUES(?,?,?,'free','',?)", (player, f'song:{song}:course:4', i, now))
            conn.execute("INSERT INTO inventory_entitlement VALUES(?,'frame_x',?,'event/x')", (player, now))
            conn.execute("INSERT INTO equipped_item VALUES(?,'frame','frame_x')", (player,))
        self.play(850000)
        self.assertLessEqual({'letter', 'season', 'wear'}, set(self.album()))
        self.assertNotIn('checklist', self.album())
        self.assertEqual(self.album()['letter'][1], now)
        self.play(850000, song=10)
        self.assertEqual(self.album()['checklist'][3], f'day/{self.w.now - 20}')

    def test_only_evidence_that_could_be_earlier_triggers_a_replay(self):
        self.world()
        self.play(945000)
        with self.w.engine.ledger.snapshot() as conn:
            self.assertTrue(memories.late(conn, self.w.fx.player))
        self.play(945100)
        with self.w.engine.ledger.snapshot() as conn:
            self.assertFalse(memories.late(conn, self.w.fx.player))


class Pages(Keepsakes):
    def fill(self, count):
        with self.w.engine.ledger.transaction() as conn:
            conn.executemany('INSERT INTO personal_memory(player,memory_key,number,kind,chart,sort_at,occurred_at,detail,'
                             'recorded_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                             ((self.w.fx.player, f'pb/{i}', i, 'pb', 'song:2:course:4', 10**9 + i, 10**9 + i,
                               '{"tags":["pb"],"before":820000,"after":850000,"delta":30000}', 1, 1)
                              for i in range(1, count + 1)))

    def test_grammar(self):
        for text, expected in (('个人回忆', ('个人回忆', 'view', None, 1, None)),
                               ('个人回忆 皇冠 3', ('个人回忆', 'view', None, 3, '皇冠')),
                               ('个人回忆 2', ('个人回忆', 'view', None, 2, None)),
                               ('回忆卡 12', ('回忆卡', 'view', 12, 1, None)),
                               ('收藏回忆 #7', ('收藏回忆', 'r2.favorite', 7, 1, None)),
                               ('取消收藏 7', ('取消收藏', 'r2.unfavorite', 7, 1, None)),
                               ('分享 回忆 5', ('分享', 'r2.share', 5, 1, '回忆')),
                               ('分享 季度 1', ('分享', 'r2.share', 1, 1, '季度')),
                               ('分享 周年', ('分享', 'r2.share', None, 1, '周年')),
                               ('确认分享', ('确认分享', 'r2.confirm', None, 1, None)),
                               ('取消分享', ('取消分享', 'r2.cancel', None, 1, None))):
            command = parse('makina ' + text)
            self.assertEqual((command.page_name, command.verb, command.number, command.page, command.preference), expected)
        for text in ('个人回忆 未知', '回忆卡 0', '分享 回忆', '分享 周年 2', '分享'):
            self.assertEqual(parse('makina ' + text).page_name, '用法')

    def test_thousands_of_rows_stay_bounded_and_out_of_range_pages_clamp(self):
        self.world()
        self.fill(5000)
        first = self.reply('makina 个人回忆')
        self.assertIn('第 1/1250 页', first.text)
        self.assertEqual(self.reply('makina 个人回忆 999999').text.count('回忆 1 · '), 1)
        self.assertIn('「重逢」里还没有回忆', self.reply('makina 个人回忆 重逢 9').text)
        with self.w.engine.ledger.snapshot() as conn:
            steps = []
            conn.set_progress_handler(lambda: steps.append(1), 1000)
            self.assertEqual(len(keepsakes.latest(conn, self.w.fx.player, 3)), 3)
            self.assertEqual(len(keepsakes.representative(conn, self.w.fx.player, 10**9, 10**9 + 9999, 3)), 1)
            self.assertLess(len(steps), 400)

    def test_favorites_are_idempotent_concurrent_and_filterable(self):
        self.world()
        self.play(945000)
        self.play(860000, song=8, full_combo_cnt=1)
        command = parse('makina 收藏回忆 2')

        def favorite(_):
            with self.w.fx.reader.grant(self.w.fx.actor) as grant:
                return self.w.engine.execute(grant, command.verb, command.number, now=self.w.now, validate=grant.verify,
                                             page_name=command.page_name, command=command)

        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(favorite, range(4)))
        self.assertEqual(sorted(r['collection_outcome'] for r in replies), ['memory_first_favorite'] + ['memory_kept'] * 3)
        self.assertEqual(self.cards()[2].revision, 1)
        self.assertIn('共 1 张', self.reply('makina 个人回忆 收藏').text)
        self.assertIn('已移出收藏', self.reply('makina 取消收藏 2').text)
        self.assertIn('本来就不在收藏里', self.reply('makina 取消收藏 2').text)
        self.assertIn('还没有放进收藏的回忆', self.reply('makina 个人回忆 收藏').text)
        self.assertIn('favorite', self.album())
        self.assertIn('没找到这张回忆', self.reply('makina 收藏回忆 99').text)

    def test_pictures_of_every_page(self):
        w = self.world()
        self.play(945000)
        self.play(860000, song=8, full_combo_cnt=1)
        self.play(1000000, song=19, best_score_rank=8, clear_cnt=1, full_combo_cnt=1, dondaful_combo_cnt=1)
        for score in (850000, 870000, 890000):
            self.play(score, song=10, at=w.now + DAY)
        self.play(905000, song=12, at=self.start + 38 * DAY)
        self.play(945000, song=10, at=w.now + 200 * DAY)
        self.reply('makina 收藏回忆 2')
        self.draw(self.reply('makina 个人回忆'), 'list')
        self.draw(self.reply('makina 个人回忆 2'), 'list-2')
        page = self.reply('makina 个人回忆 重逢')
        self.assertIn('共 1 张', page.text)
        self.assertRegex(page.text, '终于等到这一天|隔了 [0-9]+ 天|[0-9]+ 天前|旧目标')
        self.draw(page, 'list-reunion')
        self.draw(self.reply('makina 个人回忆 收藏'), 'list-favorite')
        for number, card in self.cards().items():
            self.draw(self.reply(f'makina 回忆卡 {number}'), f'card-{card.kind}-{number}')
        long_name = '合成のとても長い名前の曲 〜終わらない夏と太鼓の祭り〜 feat. テスト合唱団'
        page = self.reply('makina 回忆卡 5')
        info = page.screen.feature
        extreme = replace(info.card, song=long_name, date='这段时间 · 2026.12.01 至 2027.02.14',
                          notes=('这一页是后来补上的记录', '后来升为金合格 · 这段时间 · 2027.03.01 至 2027.03.04'),
                          quote='还记得我们第一次选中这首歌吗？过了好久好久，今天终于全连了，真想再听一遍！')
        drawn = replace(page, screen=replace(page.screen, feature=replace(info, card=extreme, favorite=True)))
        self.draw(drawn, 'card-extreme')
        page = self.reply('makina 个人回忆')
        info = page.screen.feature
        rows = tuple(replace(row, song=long_name, date='这段时间 · 2026.12.01 至 2027.02.14', favorite=True, number=1234)
                     for row in info.rows)
        self.draw(replace(page, screen=replace(page.screen, feature=replace(info, rows=rows, pending=True,
            today=(('去年的今天', rows[0]),)))), 'list-extreme')
        self.draw(self.reply('makina 回忆 2'), 'fixed-album')
        self.draw(self.reply('makina 回忆详情 14'), 'fixed-gold')


class Sharing(Keepsakes):
    def ready(self):
        w = self.world()
        self.publish_named()
        self.play(945000)
        self.play(860000, song=8, full_combo_cnt=1)
        return w

    def publish_named(self):
        publish = self.w.fx.publish
        self.w.fx.publish = lambda current: publish(dict(current, profile={'mydon_name': NAME}))

    def pending(self):
        with self.w.engine.ledger.snapshot() as conn:
            return sharing._pending(conn, self.w.fx.player)

    def test_preview_confirm_and_no_identity_anywhere(self):
        w = self.ready()
        page = self.reply('makina 回忆卡 1')
        self.assertIn(NAME, self.draw(page, 'named-card'))
        preview = self.reply('makina 分享 回忆 1')
        self.assertIn(('确认分享', 'makina 确认分享'), preview.controls)
        drawn = self.draw(preview, 'share-preview')
        sent = self.reply('makina 确认分享')
        clean = self.draw(sent, 'share-card')
        for text in (preview.text, drawn, sent.text, sent.caption, clean):
            self.assertNotIn(NAME, text)
            self.assertNotIn(w.fx.player, text)
        for word in ('星砂', '等级', '回忆 1', '还没有分享', '回忆解锁'):
            self.assertNotIn(word, sent.text + clean)
        self.assertIn('合成曲 2', clean)
        self.advance(self.w.now + DAY)
        self.assertEqual(self.album()['share'][1], self.w.now - DAY)
        again = self.album()['share']
        self.reply('makina 分享 回忆 2')
        self.reply('makina 确认分享')
        self.advance(self.w.now + DAY)
        self.assertEqual(self.album()['share'], again)

    def test_a_share_that_never_went_out_opens_no_album_page(self):
        w = self.ready()
        self.reply('makina 分享 回忆 1')

        async def refused(reply, verify):
            return False

        async def broken(reply, verify):
            raise ConnectionError

        for send in (refused, broken):
            try:
                asyncio.run(handle_text(w.fx.actor, 'makina 确认分享', w.fx.reader, w.engine, None, send_rendered=send,
                                        clock=lambda: w.now))
            except ConnectionError:
                pass
        self.reply('makina 分享 回忆 1')
        w.now += sharing.TTL + 1
        self.assertIn('已经失效', self.reply('makina 确认分享').text)
        self.advance(w.now + DAY)
        self.assertNotIn('share', self.album())
        # The next one is delivered, and a new preview must not forget it.
        self.reply('makina 分享 回忆 1')
        self.reply('makina 确认分享')
        self.reply('makina 分享 回忆 2')
        self.assertEqual(self.album()['share'][1], w.now)

    def test_cancel_expiry_missing_and_change_never_send_the_card(self):
        self.ready()
        self.assertIn('没有等待确认', self.reply('makina 确认分享').text)
        self.reply('makina 分享 回忆 1')
        self.assertIn('这次不分享', self.reply('makina 取消分享').text)
        self.assertIsNone(self.pending())
        self.assertIsNone(self.reply('makina 确认分享').card)
        self.reply('makina 分享 回忆 1')
        self.w.now += sharing.TTL + 1
        self.assertIn('已经失效', self.reply('makina 确认分享').text)
        self.reply('makina 分享 回忆 1')
        with self.w.engine.ledger.transaction() as conn:
            conn.execute("UPDATE personal_memory SET occurred_at=occurred_at-86400 WHERE number=1")
        changed = self.reply('makina 确认分享')
        self.assertIn('有了变化', changed.text)
        self.assertIsNone(changed.card)
        self.assertIn('没找到可以分享', self.reply('makina 分享 回忆 999').text)
        self.assertIsNone(self.pending())
        self.assertNotIn('share', self.album())

    def test_unavailable_providers_answer_safely(self):
        self.ready()
        with patch.object(sharing, '_provider', return_value=object()):
            for command in ('分享 季度 1', '分享 周年'):
                self.assertIn('没找到可以分享', self.reply('makina ' + command).text)

    def test_account_switch_and_revoked_binding_cannot_finish_or_read_a_share(self):
        w = self.ready()
        self.reply('makina 分享 回忆 1')
        bindings, player = w.fx.state.records, w.fx.player
        guest = '20002'
        source = PublicationStore(w.fx.userdata, guest)
        with source.exclusive():
            current = dict(w.fx.current, _meta=dict(w.fx.current['_meta'], source_account=guest))
            source.commit({'current': json.dumps(current).encode()})
        w.fx.state.records = [(2, w.fx.actor, guest, 1, 1, w.fx.source, 0)]
        self.assertIn('没有等待确认', self.reply('makina 确认分享').text)
        self.assertIn('没找到这张回忆', self.reply('makina 回忆卡 1').text)
        self.assertIn('第一张，等下一次练习', self.reply('makina 个人回忆').text)
        # The same account under a new binding has to preview again.
        w.fx.state.records = [(9, w.fx.actor, player, 1, 1, w.fx.source, 0)]
        self.assertIsNone(self.reply('makina 确认分享').card)
        w.fx.state.records = []
        with self.assertRaises(Exception):
            self.reply('makina 确认分享')
        w.fx.state.records = bindings
        self.assertIsNotNone(self.reply('makina 确认分享').card)


if __name__ == '__main__':
    unittest.main()
