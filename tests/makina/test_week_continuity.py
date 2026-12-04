"""A practice follows the player's own pace across Mondays.

The week decides which budget a payout is booked to. It does not end a practice
the player has not finished, and no play falls between two weeks.
"""
import asyncio
import os
import sqlite3
import tempfile
import unittest

from experience import World
from taiko_bot.makina.engine import week_start
from taiko_bot.makina.service import settle_for_sheet

DAY = 86400


class WeekContinuityTests(unittest.TestCase):
    def world(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name, **options)
        self.first_week = week_start(self.w.now)
        return self.w

    def sheet(self):
        w = self.w
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def play(self, *, pool=None, play_at=None):
        self.w.play(play_at=play_at)
        # The new score version gets its own sheet before anything is settled.
        self.w.fx.offer(pool or World.pool())

    def sql(self, query, *args):
        with sqlite3.connect(self.w.path) as db:
            return db.execute(query, args).fetchall()

    def goals(self, week, *, columns='', where=''):
        return self.sql("SELECT json_extract(spec,'$.chart'), json_extract(spec,'$.category')" + columns +
                        " FROM mission WHERE week=?" + where + " ORDER BY 1,2", week)

    def paid_missions(self):
        return self.sql('SELECT week, COUNT(*) FROM reward WHERE mission_id IS NOT NULL GROUP BY week')

    def test_a_play_before_the_first_visit_of_the_week_is_paid_in_that_week(self):
        w = self.world()
        self.sheet()
        issued = len(self.goals(self.first_week))
        w.now += 8 * DAY
        self.play()
        self.assertTrue(self.sheet())
        self.assertEqual(self.paid_missions(), [(week_start(w.now), issued)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM reward WHERE kind LIKE 'Compensation%'"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM mission WHERE week=? AND status='completed'", self.first_week),
                         [(0,)])

    def test_a_play_in_a_week_the_player_skipped_is_paid_when_they_return(self):
        w = self.world()
        self.sheet()
        issued = len(self.goals(self.first_week))
        w.now += 8 * DAY
        self.play()
        w.now += 7 * DAY
        self.assertTrue(self.sheet())
        self.assertEqual(self.paid_missions(), [(week_start(w.now), issued)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM cycle'), [(2,)])

    def test_an_unfinished_practice_continues_from_where_it_started(self):
        w = self.world()
        self.sheet()
        started = ', accepted_at, baseline'
        before = self.goals(self.first_week, columns=started)
        w.now += 7 * DAY
        self.assertEqual(self.sheet(), frozenset())
        this_week = week_start(w.now)
        self.assertEqual(self.goals(this_week, columns=started), before)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='MissionContinued'"), [(len(before),)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        # Asking again changes nothing, and the play that follows is paid once.
        rows = self.sql('SELECT id,status FROM mission ORDER BY id')
        self.sheet()
        self.assertEqual(self.sql('SELECT id,status FROM mission ORDER BY id'), rows)
        self.play()
        self.assertTrue(self.sheet())
        self.assertEqual(self.paid_missions(), [(this_week, len(before))])

    def test_last_weeks_play_reported_after_the_new_week_began_is_paid_to_last_week_only(self):
        w = self.world()
        self.sheet()
        issued = len(self.goals(self.first_week))
        monday = self.first_week + 7 * DAY
        w.now = monday + 10 * 3600
        # The player opens the sheet on Monday, before last Saturday's play is synced.
        self.assertEqual(self.sheet(), frozenset())
        self.play(play_at=monday - DAY - 3600)
        self.assertTrue(self.sheet())
        self.assertEqual(self.paid_missions(), [(self.first_week, issued)])
        charts = self.sql("SELECT json_extract(m.spec,'$.chart') FROM reward r JOIN mission m ON m.id=r.mission_id")
        self.assertEqual(len(charts), len(set(charts)))
        # The same scores settle nothing further on a later visit.
        w.now += DAY
        self.sheet()
        self.assertEqual(self.paid_missions(), [(self.first_week, issued)])

    def test_a_kept_practice_stays_kept_in_the_next_week(self):
        w = self.world()
        self.sheet()
        mission, chart, category, baseline = self.sql(
            "SELECT id, json_extract(spec,'$.chart'), json_extract(spec,'$.category'), baseline FROM mission "
            "WHERE json_extract(spec,'$.category')='score_growth' LIMIT 1")[0]
        self.assertIn('约好了', asyncio.run(w.command(f'真希奈 接受 {mission}')))
        w.now += 7 * DAY
        self.sheet()
        kept = self.goals(week_start(w.now), columns=', status, baseline',
                          where=" AND json_extract(spec,'$.chart')=" + repr(chart))
        self.assertEqual(kept, [(chart, category, 'accepted', baseline)])

    def test_stage_rewards_are_measured_against_the_whole_plan_of_the_new_week(self):
        w = self.world()
        self.sheet()
        continued = len(self.goals(self.first_week))
        w.now += 8 * DAY
        # The player returns to a wider sheet than the one the practices came from.
        self.play(pool=World.pool(spare=True))
        self.assertEqual(len(self.sheet()), continued)
        this_week = week_start(w.now)
        active = self.goals(this_week, where=" AND status NOT IN ('replaced','invalid')")
        self.assertGreater(len(active), continued)
        tiers, = self.sql("SELECT COUNT(*) FROM reward WHERE week=? AND kind='WeeklyTier'", this_week)[0]
        self.assertTrue(0 < tiers < 5, tiers)


if __name__ == '__main__':
    unittest.main()
