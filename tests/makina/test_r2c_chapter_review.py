"""Archived reviews after a missing parent becomes readable. No live transport or player."""
import json
import unittest
from unittest.mock import patch

import test_r2c_equivalence as history
from experience import iso
from test_native import action
from taiko_bot.makina import chapters, correspondence, sharing
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


def corrected(cases, *, metadata):
    c = cases.opened('wahlap', action(1))
    first = dict(high_score=880000)
    if metadata:
        first.update(full_combo_cnt=1, crown='gold')
    c.w.rows[0].update(first if metadata else dict(high_score=875000))
    c.sync()  # no new play on this page
    c.sync(1, **first)
    c.sync()
    return c


def same_clock(cases):
    c = corrected(cases, metadata=False)
    w = c.w
    with cases.interrupt(w):
        c.ask()
        w.now = ANCHOR + 366 * 86400
        for name in ('季度 1', '周年'):
            cases.assertIn('820,000 → 880,000', c.ask('makina ' + name))
        paid = cases.credited(c)
    query = "SELECT kind,start_at,created_at,revision,payload FROM makina_review ORDER BY kind,start_at"
    original = c.sql(query)
    c.sync()
    with patch.object(chapters, 'summarize', wraps=chapters.summarize) as reads:
        c.ask()
        updated = c.sql(query)
        cases.assertEqual([row[:3] for row in original], [row[:3] for row in updated])
        changed = [row for old, row in zip(original, updated) if old != row]
        cases.assertEqual([(k, rev) for k, _, _, rev, _ in changed], [('season', 2), ('year', 2)])
        for _, _, _, _, raw in changed:
            entry, = json.loads(raw)['breakthroughs']
            cases.assertEqual((entry['before'], entry['after']), (875000, 880000))
        for name in ('季度 1', '周年', '分享 季度 1', '分享 周年'):
            page = c.ask('makina ' + name)
            cases.assertNotIn('820,000', page)
            if not name.startswith('分享'):
                cases.assertIn('875,000 → 880,000', page)
        cases.assertEqual(c.sql(query), updated)
        cases.assertEqual(reads.call_count, 2)
    cases.repeat(c, paid)


def weekly_share(cases, *, confirm):
    c = corrected(cases, metadata=True)
    w = c.w
    query = "SELECT start_at,created_at,revision FROM makina_review WHERE kind='week'"
    with cases.interrupt(w):
        c.ask()
        w.now = ANCHOR + WEEK + 60
        c.ask('makina 回信')
        preview = c.ask('makina 分享 回信 1')
        cases.assertIn('全连', preview)
        cases.assertIn('60,000', preview)
        issued, = c.sql(query)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
            card = correspondence.share_card(db, grant, '回信', 1, w.now)
            pending = sharing._pending(db, w.fx.player)
        paid = cases.credited(c)
    c.sync()  # five minutes, still within the preview window
    if confirm:
        cases.assertIn('重新预览', c.ask('makina 确认分享'))
        cases.assertFalse(c.sql("SELECT 1 FROM makina_visit WHERE subject='shared'"))
    else:
        c.ask()
        # A changed letter in a read-only transport check can only be rejected.
        with w.fx.reader.grant(w.fx.actor) as grant, cases.assertRaisesRegex(ValueError, '重新预览'):
            sharing.verify_share(w.engine.ledger, grant, sharing.parse('确认分享'), pending['preview'], card, w.now)
        cases.assertEqual(c.sql(query), [issued])
    for name in ('分享 回信 1', '确认分享'):
        text = c.ask('makina ' + name)
        cases.assertIn('练习 1 张不同的谱面', text)
        for claim in ('全连', '60,000', '880,000'):
            cases.assertNotIn(claim, text)
    cases.assertEqual(c.sql(query), [(*issued[:2], 2)])
    with patch.object(correspondence, '_body', wraps=correspondence._body) as read:
        cases.assertIn('修订', c.ask('makina 回信 1'))
        c.ask('makina 分享 回信 1')
        c.ask('makina 取消分享')
        read.assert_not_called()
    cases.assertEqual(c.sql(query), [(*issued[:2], 2)])
    cases.repeat(c, paid)


def monthly_comparison(cases):
    c = cases.opened('wahlap', rows=10)
    w = c.w
    c.sync(1, 2, 3, 4, 5)
    c.ask()
    w.now = correspondence._month(ANCHOR)[1] + 60
    cases.assertIn('不同谱面 5 张', c.ask('makina 月报'))
    w.rows[5].update(stage_cnt=9, update_datetime=iso(w.now - 3600))
    c.sync(1, 2, 3, 4)
    c.sync(5, 6, 7, 8, 9, seconds=9 * 86400)
    w.now = correspondence._month(w.now)[1] + 60
    # Choose the real numbered opening to check substitution after late data.
    select = correspondence._say

    def numbered(scene, facts, *args):
        if scene == 'month_open':
            line = correspondence.voice.INDEX['r22.month_open.spread']
            return line.id, line.render(facts)
        return select(scene, facts, *args)

    with patch.object(correspondence, '_say', side_effect=numbered):
        month = c.ask('makina 月报')
    cases.assertIn('上个月 6 张，这个月 9 张', month)
    cases.assertIn('有 9 张不同的谱', month)
    w.rows[9].update(stage_cnt=9, update_datetime=iso(w.now - 2 * 86400))
    c.sync()
    amended = c.ask('makina 月报')
    cases.assertIn('上个月 6 张，这个月 10 张', amended)
    cases.assertIn('有 10 张不同的谱', amended)
    cases.assertNotIn('有 9 张不同的谱', amended)
    cases.assertIn('补记', amended)
    cases.assertEqual(c.sql("SELECT revision FROM makina_review WHERE kind='month' ORDER BY start_at"),
                      [(2,), (2,)])
    with patch.object(correspondence, '_body', wraps=correspondence._body) as read:
        cases.assertEqual(c.ask('makina 月报 2'), amended.partition('\n本次收获\n')[0])
        cases.assertIn('不同谱面 6 张', c.ask('makina 月报 1'))
        read.assert_not_called()


def stable_batch(cases, kind):
    c = cases.opened('wahlap', rows=9)
    w = c.w
    starts = []
    for song in range(1, 10):
        following = correspondence._span(kind, w.now)[1]
        c.sync(song, seconds=following + 120 - w.now, high_score=860000)
        starts.append(following)
    w.now = correspondence._span(kind, w.now)[1] + 60
    command = 'makina 回信' if kind == 'week' else 'makina 月报'

    def order():
        with w.engine.ledger.snapshot() as db:
            return correspondence._order(db, w.fx.player, kind)

    cases.assertIn('合成曲 9', c.ask(command))
    cases.assertEqual(order(), starts[-4:])
    if kind == 'week':
        cases.assertIn('合成曲 9', c.ask('makina 分享 回信 4'))
    # Button from the first page, then co-timed and later catch-up requests.
    cases.assertIn('合成曲 6', c.ask(command + ' 1'))
    cases.assertEqual(order(), starts[-4:])
    w.now += 1
    cases.assertIn('合成曲 9', c.ask(command + ' 4'))
    cases.assertEqual(order(), starts[-4:] + starts[-8:-4])
    w.now += 1
    cases.assertIn('合成曲 6', c.ask(command + ' 1'))
    cases.assertEqual(order(), starts[-4:] + starts[-8:-4] + starts[:1])
    if kind == 'week':
        cases.assertIn('合成曲 9', c.ask('makina 确认分享'))
    cases.assertIn('合成曲 1', c.ask(command + ' 9'))
    w.now += 30
    with patch.object(correspondence, '_body', wraps=correspondence._body) as read:
        cases.assertIn('合成曲 9', c.ask(command))
        read.assert_not_called()


def without_week(cases, source):
    c = cases.opened(source, rows=2)
    w = c.w
    if source == 'hiroba':
        # Both ends must be inside one month, but at least one full week apart.
        c.sync(seconds=correspondence._month(w.now)[1] + 300 - w.now)
        c.sync(1, seconds=WEEK, high_score=830000)
    else:
        c.sync(1, update_datetime=None, high_score=830000)
    c.ask()
    cases.assertEqual(c.sql("SELECT reward_week FROM practice_event WHERE kind='play'"), [(None,)])
    cases.assertFalse(c.sql("SELECT name FROM makina_progress WHERE kind='week'"))
    w.now = correspondence._month(correspondence._month(w.now)[1] + 1)[1] + 60
    c.ask('makina 回信')
    c.ask('makina 月报')
    month = c.ask('makina 月报 1')
    cases.assertIn('820,000 → 830,000', month)
    cases.assertIn('不同谱面 1 张', month)
    # A whole interval within one week can be remembered without a
    # reward clock. An observation spanning two weeks cannot pick one.
    if source == 'wahlap':
        cases.assertIn('合成曲 1', c.ask('makina 回信 1'))
        cases.assertIn('10,000 分', c.ask('makina 分享 回信 1'))
    else:
        cases.assertNotIn('合成曲 1', c.ask('makina 回信 1'))
        cases.assertIn('没找到可以分享', c.ask('makina 分享 回信 1'))
    cases.assertFalse(c.sql('SELECT * FROM weekly_reward_opportunity'))


def across_platforms(cases, bind):
    c = cases.opened('wahlap')
    w = c.w
    # The weekly letter must precede the monthly one, including when the anchor week spans New Year.
    w.now = correspondence._month(w.now)[1] + WEEK
    onebot, official = w.fx.actor, 'qq_official:calendar'
    bind(w, official)
    w.fx.actor = official
    c.ask()
    w.fx.actor = onebot
    c.sync(1, high_score=895000, full_combo_cnt=1, crown='gold')
    c.ask()
    play = c.scalar("SELECT id FROM practice_event WHERE kind='play'")
    query = "SELECT start_at,created_at,revision,payload FROM makina_review WHERE kind=?"
    end = correspondence._month(w.now)[1]
    for kind, title, after in (('week', '回信', correspondence._span('week', w.now)[1]), ('month', '月报', end)):
        w.now = after + 60
        w.fx.actor = official
        command = 'makina ' + title + ' 1'
        cases.assertNotIn('895,000', c.ask(command))
        start, written, rev, raw = c.sql(query, kind)[0]
        initial = json.loads(raw)
        cases.assertEqual(initial['moments'], [])
        if kind == 'week':
            cases.assertNotIn('895,000', c.ask('makina 分享 回信 1'))
        paid = cases.credited(c)
        w.fx.actor = onebot
        if kind == 'week':
            cases.assertIn('原会话', c.ask('makina 确认分享'))
        with patch.object(correspondence, '_body', wraps=correspondence._body) as read:
            letter = c.ask(command)
            cases.assertIn('补记', letter)
            cases.assertIn('895,000', letter)
            cases.assertIn('全连', letter)
            amended, = c.sql(query, kind)
            cases.assertEqual(amended[:3], (start, written, rev + 1))
            payload = json.loads(amended[-1])
            for field in set(initial) - {'moments', 'changes', 'notes'}:
                cases.assertEqual(payload[field], initial[field], field)
            w.fx.actor = official
            if kind == 'week':
                cases.assertIn('重新预览', c.ask('makina 确认分享'))
                cases.assertIn('没有找到', c.ask(f'makina 加入清单 自主 {play}'))
                cases.assertFalse(c.sql('SELECT * FROM practice_checklist'))
                cases.assertIn('895,000', c.ask('makina 分享 回信 1'))
                c.ask('makina 取消分享')
            cases.assertEqual(c.ask(command), letter)
            read.assert_not_called()
        cases.assertEqual(c.sql(query, kind), [amended])
        cases.assertEqual(cases.credited(c), paid)
    # Appending a genuinely new PB on another chart does not disprove
    # a previously verified comparison on this account.
    c.sync(2, high_score=865000, update_datetime=iso(end - 3600))
    for actor in (official, onebot):
        w.fx.actor = actor
        page = c.ask('makina 月报 1')
        cases.assertIn('820,000 → 895,000', page)
        cases.assertIn('820,000 → 865,000', page)


def many_notes(cases, c):
    c.ask()
    c.sync(1, high_score=830000)
    c.ask()
    c.w.now = ANCHOR + WEEK + 60
    c.ask('makina 回信')
    for song in range(2, 7):
        c.sync(song, high_score=840000, update_datetime=iso(ANCHOR + WEEK - 3600 + song * 60))
        letter = c.ask('makina 回信')
    cases.assertIn('共练了 6 张不同的谱面', letter)
    cases.assertIn('合成曲 5', letter)
    cases.assertNotIn('合成曲 4', letter)
    cases.assertEqual(letter.count('补记 ·'), 2)
    cases.assertIn('练习 6 张不同的谱面', c.ask('makina 分享 回信 1'))
    cases.assertEqual(len(json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='week'"))['notes']), 5)
    cases.assertEqual(c.ask('makina 回信 1'), letter.partition('\n本次收获\n')[0])


class ChapterReview(unittest.TestCase):
    def setUp(self):
        self.cases = history.EqualEvidence()
        self.addCleanup(self.cases.doCleanups)

    def test_a_real_pb_with_the_same_play_clock_and_a_new_baseline(self):
        same_clock(self.cases)

    def test_late_corrections_before_weekly_preview_and_confirmation(self):
        for confirm in (True, False):
            with self.subTest(confirm=confirm):
                weekly_share(self.cases, confirm=confirm)

    def test_monthly_comparison_and_opening_use_current_evidence(self):
        monthly_comparison(self.cases)

    def test_simultaneous_and_following_batches_cannot_renumber_old_actions(self):
        for kind in ('week', 'month'):
            with self.subTest(kind=kind):
                stable_batch(self.cases, kind)

    def test_backfill_without_a_reward_week_honors_the_period_boundary(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                without_week(self.cases, source)

    def test_readers_of_the_same_account_can_add_verified_details_to_an_empty_highlight(self):
        def bind(w, actor):
            w.fx.state.records.append((2, actor, w.fx.player, 1, 1, 'wahlap', 0))

        across_platforms(self.cases, bind)

    def test_letter_with_many_delayed_records_and_long_title(self):
        import asyncio
        from functools import partial
        from experience_r2 import Room
        from test_r2b_letters import Pictures
        from test_r2c_practice import Practice

        c = Practice()
        self.addCleanup(c.doCleanups)
        self.w = c.setup_world(rows=6)
        title = '星空を渡る夏の夕暮れ ～ 合成曲 6 と長い長い題名の練習 ～ Extra Long Mix'
        for leaf in ('song_data.json', 'song_data_raw.json'):
            path = self.w.fx.songs / leaf
            songs = json.loads(path.read_text())
            songs[5]['song_name'] = title
            path.write_text(json.dumps(songs, ensure_ascii=False))
        many_notes(self.cases, c)
        self.w.reply = partial(Room.reply, self.w)
        page = asyncio.run(Pictures.sample(self, 'r2c-delayed-long', 'makina 回信'))
        self.assertIn(title, page.text)
