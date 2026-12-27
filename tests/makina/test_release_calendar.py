"""Official Shanghai rollout and the ISO week spanning the calendar year, on both ledgers."""
from datetime import datetime
import json
import unittest

from experience import iso
import test_r2c_practice as practice
from test_r2c_cutover import begin, stable
from taiko_bot.makina import bond_catalog, chapters, correspondence, goal_rewards, release_calendar, wardrobe_catalog
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start


def at(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=SHANGHAI).timestamp())


FIRST, JAN, NEXT, SPRING = map(at, ('2026-12-28', '2027-01-01', '2027-01-04', '2027-03-22'))


def receipt(c, when, score, *, observed=None):
    w = c.w
    w.now = when if observed is None else observed
    row = w.rows[0]
    row.update(stage_cnt=row['stage_cnt'] + 1, high_score=score, update_datetime=iso(when))
    w.publish(w.now)
    c.ask()


def slots(c):
    return c.sql('SELECT week,count(slot),sum(growth) FROM weekly_reward_opportunity GROUP BY week ORDER BY week')


def period(c, kind, start):
    payload, = c.sql('SELECT payload FROM makina_review WHERE kind=? AND start_at=?', kind, start)
    return json.loads(payload[0])


def cross_year(c):
    w = begin(c, FIRST - 1800)
    c.ask('makina')
    c.assertEqual(c.count(), 0)
    receipt(c, FIRST - 1, 821000)
    c.assertIn('2026-12-28', c.ask('makina 自主练习'))
    c.assertEqual((c.count(), slots(c)), (0, []))
    receipt(c, FIRST, 822000)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    receipt(c, JAN - 1, 823000)
    receipt(c, JAN, 824000)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    c.assertIn('12 月月报', c.ask('makina 月报'))
    receipt(c, NEXT - 1, 825000)
    c.assertEqual(c.sql("SELECT start_at FROM makina_review WHERE kind='week' AND start_at=?", FIRST), [])
    receipt(c, NEXT, 826000)
    c.assertEqual(slots(c), [(FIRST, 1, 8), (NEXT, 1, 8)])
    c.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='play' ORDER BY occurred_at"),
                  [(t, FIRST) for t in (FIRST, JAN - 1, JAN, NEXT - 1)] + [(NEXT, NEXT)])
    letter = c.ask('makina 回信')
    c.assertIn('12月28日 至 1月3日', letter)
    c.assertIn('自主练习', letter)
    first = period(c, 'week', FIRST)
    c.assertEqual((first['counts']['charts'], first['independent']), (1, 1))
    number = first['next'][0]['play']
    command = f'makina 加入清单 自主 {number}'
    c.assertIn('加好了', c.ask(command))
    c.assertIn('已经在清单里', c.ask(command))
    c.assertEqual(c.scalar('SELECT count(*) FROM practice_checklist'), 1)
    c.assertEqual(c.scalar('SELECT count(*) FROM practice_target'), 0)
    c.assertEqual(c.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)
    grace = c.scalar('SELECT grace_end FROM cycle WHERE week=?', FIRST)
    c.assertEqual(grace, at('2027-01-05'))
    bond = 'SELECT coalesce(sum(bond),0) FROM reward WHERE week=?'
    w.now = grace - 1
    c.ask()
    c.assertEqual(c.scalar(bond, FIRST), 0)
    w.now = grace
    c.ask()
    c.assertEqual(c.scalar(bond, FIRST), 1)
    w.now = at('2027-02-01')
    c.assertIn('1 月月报', c.ask('makina 月报'))
    def ids(low, high):
        return {v for v, in c.sql('SELECT id FROM practice_event WHERE occurred_at>=? AND occurred_at<?', low, high)}

    for kind, start, low, end in (('month', at('2026-12-01'), FIRST, JAN),
                                   ('month', JAN, JAN, w.now), ('week', FIRST, FIRST, NEXT)):
        current = period(c, kind, start)
        c.assertEqual(set(current['ids']), ids(low, end))
        c.assertEqual(current['counts']['charts'], 1)
    stable(c)


def late(c):
    w = begin(c, FIRST + 3600)
    c.ask()
    receipt(c, NEXT - 1, 823000, observed=NEXT + 240)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    c.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='play'"), [(NEXT - 1, FIRST)])
    c.sync(2, seconds=WEEK, high_score=834000, update_datetime=None)
    c.ask()
    c.assertEqual(c.count('occurred_at IS NULL AND reward_week IS NULL'), 2)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    c.assertGreater(w.now, NEXT + WEEK)
    stable(c)


def hiroba(c):
    begin(c, FIRST + 1200)
    c.ask()
    receipt(c, JAN - 60, 823000)
    receipt(c, JAN + 60, 824000)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    receipt(c, NEXT + 60, 825000)
    c.assertEqual(c.count("kind='play' AND grade='B' AND reward_week IS NULL AND occurred_at IS NULL"), 1)
    c.assertEqual(slots(c), [(FIRST, 1, 8)])
    receipt(c, NEXT + 300, 826000)
    c.assertEqual(slots(c), [(FIRST, 1, 8), (NEXT, 1, 8)])
    c.assertEqual(c.count('occurred_at IS NOT NULL'), 0)
    stable(c)


class OfficialCalendar(unittest.TestCase):
    def test_four_midnights(self):
        self.assertEqual(release_calendar.ANCHOR, FIRST)
        self.assertEqual(SHANGHAI.key, 'Asia/Shanghai')
        self.assertEqual(datetime.fromtimestamp(FIRST, SHANGHAI).isoformat(), '2026-12-28T00:00:00+08:00')
        self.assertEqual((JAN - FIRST, NEXT - FIRST, SPRING - FIRST), (4 * 86400, WEEK, 12 * WEEK))
        self.assertEqual(goal_rewards.TABLES[0][0], at('2026-12-21'))
        self.assertEqual(goal_rewards.table(FIRST - WEEK), goal_rewards.table(FIRST))
        self.assertIsNone(bond_catalog.table(FIRST - WEEK))
        self.assertEqual(bond_catalog.table(FIRST)['starts'], '2026-12-28')
        for tick, previous, next_week, before, after in (
                (FIRST, (2026, 52), (2026, 53), 0, 1), (JAN, (2026, 53), (2026, 53), 1, 1),
                (NEXT, (2026, 53), (2027, 1), 1, 1), (SPRING, (2027, 11), (2027, 12), 1, 2)):
            for instant, week, chapter in ((tick - 1, previous, before), (tick, next_week, after)):
                with self.subTest(instant=instant):
                    self.assertEqual(datetime.fromtimestamp(week_start(instant), SHANGHAI).isocalendar()[:2], week)
                    self.assertEqual(chapters.season_at(instant), chapter)
                    self.assertEqual(sum(t.start <= instant for t in wardrobe_catalog.THEMES), chapter)
        self.assertEqual(correspondence._month(JAN - 1), (at('2026-12-01'), JAN))
        self.assertEqual(correspondence._month(JAN), (JAN, at('2027-02-01')))
        self.assertEqual([datetime.fromtimestamp(t.start, SHANGHAI).date().isoformat() for t in wardrobe_catalog.THEMES],
                         ['2026-12-28', '2027-03-22', '2027-06-14', '2027-09-06', '2027-11-29'])

    def run_case(self, check, source='wahlap'):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        c.setup_world(source=source, rows=0, now=FIRST - 3600)
        check(c)

    def test_same_chart_and_real_letter(self):
        self.run_case(cross_year)

    def test_late_and_undated(self):
        self.run_case(late)

    def test_bounded_receipts(self):
        self.run_case(hiroba, 'hiroba')
