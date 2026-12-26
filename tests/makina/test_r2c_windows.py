"""Every grouped SQL input must match reading each individual closed letter."""
from unittest import TestCase
from unittest.mock import patch

import test_r2c_practice as practice
from taiko_bot.makina import chapter_windows, chapters
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class ClosedWindows(TestCase):
    setup = practice.Practice.setup_world
    ask = practice.Practice.ask

    def test_overlapping_periods_keep_the_exact_sql_bounds_and_order(self):
        w = self.setup(rows=1)
        self.ask()
        player = w.fx.player
        with w.engine.ledger.transaction() as conn:
            # A reward week can start before the first day of a letter.
            # Intervals can also be observed several seasons later or
            # merely touch an edge. They must not borrow the other bound.
            for i in range(1, 1700):
                start = ANCHOR + (i - 6) * 86400
                week = None if i % 2 else ANCHOR + (i - 6) // 7 * WEEK
                low = None if i % 11 == 0 else start - (i % 3) * WEEK
                observed = start if i % 3 else start + 57 * WEEK
                key = f'revision/{i - 1}' if i % 71 == 0 else f'event/{i}'
                conn.execute("""INSERT INTO practice_event(id,player,chart,kind,event_key,publication,grade,
                             interval_start,interval_end,reward_week,spec,detail,observed_at)
                             VALUES(?,?,'song:1:course:4','play',?,?,'B',?,?,?,'{}','{}',?)""",
                             (i, player, key, str(i), low, start, week, observed))
            for day in (0, 1, 4, 83, 84, 112, 421):
                origin = chapters.Origin(ANCHOR + day * 86400, 'visit', False)
                all_periods = list(chapters._ended(origin, ANCHOR + 230 * WEEK))
                for periods in (all_periods, all_periods[::2], all_periods[-1:], []):
                    with self.subTest(day=day, count=len(periods)):
                        def ids(rows):
                            return [row['id'] for row in rows]

                        separate = {p: ids(chapter_windows.read(conn, player, *p[2:])) for p in periods}
                        with patch.object(chapter_windows, 'read', wraps=chapter_windows.read) as read:
                            combined = {p: ids(rows) for p, rows in chapter_windows.together(conn, player, periods)}
                        self.assertEqual(combined, separate)
                        years = [p[1] for p in combined if p[0] == 'year']
                        self.assertEqual(years, sorted(years))
                        if periods is all_periods:
                            self.assertLess(read.call_count, len(periods) * .65)
                        else:
                            self.assertLessEqual(read.call_count, len(periods))
