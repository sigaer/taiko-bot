"""Every grouped SQL input must match reading each individual closed letter."""
import json
from unittest import TestCase
from unittest.mock import patch

import test_r2c_practice as practice
from taiko_bot.makina import chapter_evidence, chapter_windows, chapters, habits
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


def check_corrections(w):
    from taiko_bot.makina import continuous_history, keepsake_days, practice_revision
    player = w.fx.player
    with w.engine.ledger.transaction() as tx:
        tx.execute("INSERT INTO player VALUES('other',?,'{}','{}')", (ANCHOR,))

        def event(index, kind, key, account=player, week=ANCHOR):
            statement = """INSERT INTO practice_event(id,player,chart,kind,event_key,publication,grade,
                           occurred_at,reward_week,spec,detail,observed_at)
                           VALUES(?,?,'song:2:course:4',?,?,?,'A',?,?,'{"category":"replay"}','{}',?)"""
            values = (index, account, kind, key, str(index), week + 5, week, week + 10)
            # Simulate imported explicit IDs, including negative ones.
            # The normal runtime INSERT always allocates its own next id.
            if getattr(tx, 'postgres', False):
                tx.cursor.execute(statement.replace('?', '%s'), values)
            else:
                tx.execute(statement, values)

        def compare(ids):
            original = [r[0] for r in tx.execute('SELECT id FROM practice_event e WHERE player=? AND id<0 AND '
                        + practice_revision.current() + ' ORDER BY id', (player,))]
            assert original == ids
            assert [r['event_id'] for r in continuous_history.records(tx, player, through=-1)] == ids
            assert [r[0] for r in chapter_windows.read(tx, player, ANCHOR, ANCHOR + WEEK)] == ids
            expected = 1 if ids else None
            assert habits.read(tx, player, ANCHOR + 3 * WEEK).records == int(bool(ids))
            assert habits.read(tx, player, ANCHOR + 4 * WEEK).records == 0
            assert keepsake_days.totals(tx, player, [ANCHOR]) == {
                ANCHOR: dict(charts=expected, practice_days=expected)}

        compare([])
        event(-3, 'play', 'one')
        event(-2, 'play', 'two')
        event(-1, 'correction', 'hidden')
        compare([-3, -2])
        event(1, 'correction', 'revision/-3', account='other')
        compare([-3, -2])
        # Neither the reward-week window nor the progress page contains
        # the later row. Its withdrawal must still be visible to both.
        event(2, 'correction', 'revision/-3', week=ANCHOR + 4 * WEEK)
        compare([-2])
        event(3, 'play', 'revision/-2', week=ANCHOR + 10 * WEEK)
        compare([])
        assert [r[0] for r in chapter_windows.read(tx, player, ANCHOR + 10 * WEEK, ANCHOR + 11 * WEEK)] == [3]


def unusable_counter(c):
    w, player = c.w, c.w.fx.player
    c.sync(1)
    c.ask()
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as tx:
        def totals():
            chapter = chapter_evidence.summarize(tx, grant, ANCHOR, ANCHOR + WEEK, w.now)
            return habits.read(tx, player, w.now), chapter['records']

        expected = (habits.Habits(True, 1, 1), 1)
        assert totals() == expected
        for i, invalid in enumerate(([], {}, None, True, '9', -1, 0, 1.5)):
            detail = json.dumps({'current_observation': {'record': {'stage_cnt': invalid}}})
            tx.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                interval_start,interval_end,reward_week,spec,detail,observed_at)
                VALUES(?,'song:2:course:4','play',?,'old','B',?,?,?,'{}',?,?)""",
                       (player, f'bad/{i}', ANCHOR + 1, ANCHOR + 60, ANCHOR, detail, w.now))
        assert totals() == expected


class ClosedWindows(TestCase):
    setup = practice.Practice.setup_world
    ask = practice.Practice.ask

    def test_bad_interval_counters_do_not_hide_trusted_practice(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        c.setup_world(rows=3, source='hiroba')
        c.ask()
        unusable_counter(c)

    def test_corrections_beyond_a_page_or_chapter_still_exclude_the_original(self):
        w = self.setup(rows=1)
        self.ask()
        check_corrections(w)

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
