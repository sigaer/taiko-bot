"""Backfill, uncertain dates and original annual letters. The same journeys run against both ledgers."""
from dataclasses import replace
from datetime import datetime
from itertools import permutations
import json
import unittest
from unittest.mock import patch

from experience import iso
import test_r2c_equivalence as history
import test_r2c_practice as practice
from taiko_bot.makina import anniversary_moments, chapter_evidence, chapters, correspondence
from taiko_bot.makina.ledger import encode
from taiko_bot.makina.release_calendar import WEEK
from taiko_bot.makina.reward_weeks import SHANGHAI

DAY = 86400
LETTER = "SELECT created_at,revision,payload FROM makina_review WHERE kind='year'"


def _check_fresh(cases, c, saved):
    w = c.w
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
        start = chapters.origin(db, w.fx.player, w.now)
        rebuilt = chapters._year(db, grant, start, 1, w.now)
    cases.assertEqual(json.loads(encode(rebuilt)), saved)


def across_new_year(cases):
    c = cases.opened('hiroba', rows=4)
    w = c.w
    start = w.now
    c.sync()
    c.sync(1, 2, 3, 4, seconds=WEEK, high_score=830000)
    c.ask()
    cases.assertEqual(c.count("kind='play' AND reward_week IS NULL"), 4)
    w.now = correspondence._month(w.now)[1] + 60
    cases.assertNotIn('830,000', c.ask('makina 月报'))
    cases.assertNotIn('830,000', c.ask('makina 月报 1'))
    w.now = start + 366 * DAY
    year = c.ask('makina 周年')
    cases.assertIn('4 条记录还不能确定月份', year)
    cases.assertIn('这段时间 · 2026.12.', year)
    cases.assertIn(' 至 2027.01.', year)
    cases.assertNotIn('每月的鼓点', year)
    cases.assertEqual(year.count('练习周无法确定'), 1)
    data = json.loads(c.sql(LETTER)[0][-1])
    cases.assertIsNone(data['first'])
    cases.assertEqual(data['months'], [])
    cases.assertIsNone(data['moments'][0]['occurred_at'])
    _check_fresh(cases, c, data)


def backfill(cases):
    c = cases.opened('wahlap', rows=4)
    w = c.w
    start = w.now
    for index in range(13):
        c.sync(1, 2, 3, seconds=28 * DAY if index else 300, high_score=831000 + 2000 * index)
        c.ask()
    w.now = start + 366 * DAY
    with patch.object(chapter_evidence, 'period_experiences', wraps=chapter_evidence.period_experiences) as calls:
        c.ask('makina 周年')
        # The only extra checks possible here are the first record and explicitly starred goals.
        annual, = [args for args, _ in calls.call_args_list if args[-1] - args[-2] >= 365 * DAY]
        cases.assertLessEqual(len(annual[3]), chapter_evidence.CANDIDATES + 1)
    created, revision, raw = c.sql(LETTER)[0]
    cases.assertEqual(revision, 1)
    original = json.loads(raw)
    cases.assertEqual(original['records'], 39)
    cases.assertEqual(len({item['chart'] for item in original['moments']}), 3)
    for moment in original['moments']:
        cases.assertNotIn('pending_history', moment)
        restored = chapter_evidence.unpack(dict(moment, pending_history=True))
        cases.assertFalse(restored.pending_history)
        cases.assertNotIn('pending_history', chapter_evidence.pack(restored))
    cases.assertEqual([(item['occurred_at'] - start) // DAY for item in original['moments']], [0, 168, 336])
    _check_fresh(cases, c, original)
    bookmark = "SELECT number,occurred_at FROM personal_memory WHERE memory_key='year/1'"
    saved = c.sql(bookmark)
    cases.assertEqual(len(saved), 1)
    cases.assertIn('分享预览', c.ask('makina 分享 周年'))
    # A late publication proves a later play in the closed year. Only the affected letter is revised.
    c.sync(4, high_score=980000, update_datetime=iso(start + 350 * DAY))
    cases.assertIn('重新预览', c.ask('makina 确认分享'))
    cases.assertIn('980,000', c.ask('makina 周年'))
    changed = c.sql(LETTER)
    cases.assertEqual(changed[0][:2], (created, 2))
    data = json.loads(changed[0][-1])
    cases.assertEqual(data['records'], 40)
    cases.assertEqual(data['moments'][-1]['occurred_at'], start + 350 * DAY)
    _check_fresh(cases, c, data)
    c.sync(4, high_score=995000)
    c.ask()
    paid = cases.credited(c)
    with patch.object(chapters, 'summarize', wraps=chapters.summarize) as read:
        for name in ('周年', '周年', '分享 周年', '确认分享'):
            text = c.ask('makina ' + name)
            cases.assertIn('980,000', text)
            cases.assertNotIn('995,000', text)
        read.assert_not_called()
    cases.assertEqual(c.sql(LETTER), changed)
    cases.assertEqual(c.sql(bookmark), saved)
    cases.assertEqual(cases.credited(c), paid)


class AnnualEvidence(unittest.TestCase):
    def setUp(self):
        self.cases = history.EqualEvidence()
        self.addCleanup(self.cases.doCleanups)

    def test_verified_year_unknown_month(self):
        across_new_year(self.cases)

    def test_late_play_uses_its_clock_and_does_not_renumber_the_anniversary(self):
        backfill(self.cases)

    def test_an_extended_practice_span_rebuilds_the_same_selection_as_the_amendment(self):
        c = self.cases.opened('wahlap')
        start = c.w.now
        for i in range(13):
            c.sync(1, seconds=DAY if i else 300, high_score=831000 + i * 1000)
            c.ask()
        for day, song, score in ((150, 2, 820050), (177, 1, 843010), (300, 3, 820050)):
            c.sync(song, seconds=start + day * DAY + 300 - c.w.now, high_score=score)
            c.ask()
        c.w.now = start + 366 * DAY
        c.ask('makina 周年')
        self.assertEqual(json.loads(c.sql(LETTER)[0][-1])['moments'][1]['chart'], 'song:2:course:4')
        c.sync(3, high_score=820100, update_datetime=iso(start + 360 * DAY))
        c.ask('makina 周年')
        _, revision, raw = c.sql(LETTER)[0]
        self.assertEqual(revision, 2)
        self.assertEqual(json.loads(raw)['moments'][1]['chart'], 'song:2:course:4')
        _check_fresh(self.cases, c, json.loads(raw))

    def test_leap_day_crown_wins_over_another_nearby_pb_and_ties_are_stable(self):
        def at(day):
            return int(datetime.fromisoformat(day).replace(tzinfo=SHANGHAI).timestamp())

        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=3, now=at('2027-12-31 09:00'))
        c.ask()
        c.sync(1, high_score=900000)
        c.ask()
        c.sync(2, seconds=at('2028-02-29 10:00') - w.now, high_score=830000, full_combo_cnt=1, crown='gold')
        c.ask()
        c.sync(3, seconds=at('2028-03-01 10:00') - w.now, high_score=910000)
        c.ask()
        c.sync(1, seconds=at('2028-05-01 10:00') - w.now, high_score=901000)
        c.ask()
        w.now = at('2028-12-31')
        letter = c.ask('makina 周年')
        self.assertIn('2027.12.31 至 2028.12.30', letter)
        self.assertIn('2028.02.29', letter)
        self.assertIn('获得全连皇冠', letter)
        data = json.loads(c.sql(LETTER)[0][-1])
        self.assertEqual(data['excerpt_count'], 3)
        first, crown, last = map(chapter_evidence.unpack, data['moments'][:data['excerpt_count']])
        self.assertEqual(crown.crown, 'full_combo')
        second = replace(crown, chart='song:3:course:4', key='tie', keys=('tie',), event_ids=(999,))
        repaired = replace(first, event_ids=(1234,), occurred_at=first.occurred_at + DAY)
        for order in permutations((first, crown, second, repaired, last)):
            chosen, count = anniversary_moments.select(order, set(), 4, False)
            self.assertEqual(count, 3)
            self.assertEqual(chosen, [first, crown, last])
