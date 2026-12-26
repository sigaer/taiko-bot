"""Small counterexamples for long, highly skewed practice histories."""
from collections import defaultdict
import json
import unittest
from unittest.mock import patch

from experience import iso
import test_r2c_practice as practice
from taiko_bot.makina import checklist_completion, continuous_history, memories, practice_progress, practice_revision, progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class SingleChart(unittest.TestCase):
    setup_world = practice.Practice.setup_world
    ask = practice.Practice.ask
    sync = practice.Practice.sync
    sql = practice.Practice.sql
    scalar = practice.Practice.scalar

    def assert_history(self):
        w = self.w
        with w.engine.ledger.snapshot() as tx:
            self.assertTrue(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))

    def new_song(self, number):
        self.w.rows.append(dict(song_no=number, level=4, stage_cnt=0, high_score=0, best_score_rank=0,
                                clear_cnt=0, full_combo_cnt=0, dondaful_combo_cnt=0, crown='played'))

    def check_week(self, expected, stamp, chart):
        with patch.object(continuous_history, 'records', wraps=continuous_history.records) as reads:
            self.ask()
        self.assertEqual([call.kwargs['weeks'] for call in reads.call_args_list if call.kwargs.get('weeks')],
                         [(expected,)])
        for call in reads.call_args_list:
            self.assertTrue(any(call.kwargs.get(k) is not None for k in ('weeks', 'after', 'through', 'crowns_only')),
                            call.kwargs)
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='week'"), [(stamp, chart)])
        self.assert_history()

    def test_earlier_fourth_direction_restores_week_without_moving_a_favorite(self):
        w = self.setup_world(rows=2)
        self.ask()
        self.sync(1, high_score=850000)
        self.ask()
        self.new_song(3)
        self.sync(3, high_score=810000, best_score_rank=4)
        self.ask()
        earlier = w.now + 400
        self.assertFalse(self.sql("SELECT 1 FROM growth_memory WHERE kind='week'"))
        self.sync(1, seconds=WEEK)
        self.ask()
        self.new_song(4)
        self.sync(4, high_score=810000, best_score_rank=4, clear_cnt=1, crown='silver')
        self.check_week(ANCHOR + WEEK, w.now - 15, 'song:4:course:4')
        first = self.scalar("SELECT MIN(number) FROM personal_memory WHERE chart='song:1:course:4'")
        self.assertIsNotNone(first)
        self.ask(f'makina 收藏回忆 {first}')
        favorite = 'SELECT memory_key,number,favorite_at FROM personal_memory WHERE favorite_at IS NOT NULL'
        saved = self.sql(favorite)
        self.assertEqual(len(saved), 1)
        self.sync(2, seconds=WEEK, full_combo_cnt=1, crown='gold', update_datetime=iso(earlier))
        self.check_week(ANCHOR, earlier, 'song:2:course:4')
        self.assertEqual(self.sql(favorite), saved)
        self.assertEqual(self.sql("SELECT occurred_at FROM growth_memory WHERE kind='fc'"), [(earlier,)])

    def test_first_score_and_tied_new_charts_include_the_previous_play_in_the_same_week(self):
        w = self.setup_world(rows=1)
        self.ask()
        for _ in range(3):
            self.sync(1, seconds=WEEK)
            self.ask()
        self.new_song(2)
        self.new_song(3)
        self.sync(2, 3, high_score=810000, best_score_rank=4, clear_cnt=1, crown='silver')
        self.check_week(ANCHOR + 3 * WEEK, w.now - 15, '')
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='score'"), [(w.now - 15, '')])

    def test_tied_tenth_discovery_after_repeat_only_weeks(self):
        w = self.setup_world(rows=1)
        self.ask()
        for number in range(2, 9):
            self.new_song(number)
        self.sync(1)
        self.sync(*range(2, 9), high_score=810000, best_score_rank=4, clear_cnt=1, crown='silver')
        self.ask()
        for _ in range(3):
            self.sync(1, seconds=WEEK)
            self.ask()
        for number in range(9, 12):
            self.new_song(number)
        self.sync(*range(9, 12), high_score=810000, best_score_rank=4)
        with patch.object(continuous_history, 'records', wraps=continuous_history.records) as reads:
            self.ask()
        self.assertEqual([call.kwargs['weeks'] for call in reads.call_args_list if call.kwargs.get('weeks')],
                         [(ANCHOR, ANCHOR + 3 * WEEK, None)])
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='explore10'"),
                         [(w.now - 15, '')])
        self.assert_history()

    def test_undated_discovery_with_no_reward_week_still_contributes_to_the_tenth(self):
        w = self.setup_world(rows=1)
        self.new_song(2)
        self.sync()
        self.ask()
        self.sync(2, update_datetime=None, high_score=810000, best_score_rank=4)
        self.ask()
        self.assertEqual(self.sql("SELECT reward_week FROM practice_event WHERE kind='play'"), [(None,)])
        for number in range(3, 12):
            self.new_song(number)
        self.sync(*range(3, 12), seconds=WEEK, high_score=810000, best_score_rank=4)
        self.ask()
        self.assertEqual(self.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='explore10'"),
                         [(w.now - 15, '')])
        self.assert_history()

    def pair(self, *, source="wahlap"):
        w = self.setup_world(rows=2, source=source)
        self.ask()
        self.sync(1, 2)
        self.ask()
        for number, in self.sql("SELECT id FROM practice_event WHERE kind='play'"):
            self.ask(f'makina 加入清单 自主 {number}')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM practice_checklist'), 2)
        self.sync()  # the next interval is wholly after addition
        return w

    def test_old_intervals_precede_two_later_play_clocks(self):
        self.pair()
        self.sync(1, 2, update_datetime=None)
        self.sync(1)
        self.sync(2, seconds=86400)
        self.ask()
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM practice_event WHERE occurred_at IS NULL"), 2)
        page = self.ask('makina 回忆详情 40')
        self.assertIn('清单上的歌都练过了', page)
        self.assertNotIn('2027-01-05', page)
        self.assertIn('2027-01-04', page)

    def test_later_last_song_dates_the_page_despite_the_other_songs_interval(self):
        self.pair()
        self.sync(1, update_datetime=None)
        self.sync(2, seconds=86400)
        self.ask()
        self.assertIn('2027-01-05', self.ask('makina 回忆详情 40'))

    def test_cross_midnight_interval_and_later_exact_attempt_cannot_date_first_completion(self):
        self.pair()
        self.sync(1)
        self.sync(2, seconds=86400, update_datetime=None)
        self.sync(2)
        self.ask()
        self.assertIn('时间未记录完整', self.ask('makina 回忆详情 40'))

    def test_cross_week_interval_before_a_monday_replay_does_not_establish_monday(self):
        self.pair()
        self.sync(1)
        self.sync(2, seconds=WEEK, update_datetime=None)
        self.sync(2)
        self.ask()
        self.assertIn('时间未记录完整', self.ask('makina 回忆详情 40'))

    def test_older_hiroba_intervals_can_prove_the_day_but_never_a_play_time(self):
        self.pair(source='hiroba')
        self.sync(1, 2)
        self.sync(1, 2, seconds=WEEK)
        self.ask()
        self.assertEqual(self.sql("SELECT occurred_at,item_id FROM growth_memory WHERE kind='checklist'"),
                         [(None, f'day/{ANCHOR}')])
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM practice_event WHERE occurred_at IS NOT NULL"), 0)
        self.assertIn('2027-01-04', self.ask('makina 回忆详情 40'))

    def test_two_attempts_cannot_both_be_assigned_the_time_of_the_last(self):
        self.pair()
        self.sync(1)
        self.sync(2, seconds=86400, stage_cnt=11)
        self.ask()
        self.assertIn('时间未记录完整', self.ask('makina 回忆详情 40'))

    def test_unfinished_list_preserves_time_precision_and_ignores_withdrawn_plays(self):
        w = self.setup_world(rows=2)
        self.ask()
        player = w.fx.player
        songs = ['song:1:course:4', 'song:2:course:4']
        start = w.now

        def insert(chart, when, *, interval=False, duration=1, observed=None, revision=None):
            key = f'revision/{revision}' if revision else f'event/{chart}/{when}/{observed}'
            return tx.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                           occurred_at,interval_start,interval_end,spec,detail,observed_at)
                           VALUES(?,?,?,?,'lab','B',?,?,?,'{}','{}',?)""",
                              (player, chart, 'correction' if revision else 'play', key, None if interval else when,
                               when, when + duration, observed or when + duration + 1)).lastrowid

        def check(expected=None):
            # Preserve the exact boolean from the old aggregate, then assert the
            # complete range of plausible times separately for each history.
            rows = tx.execute(f"""SELECT COUNT(e.id),MIN(e.occurred_at) FROM practice_checklist c
                  LEFT JOIN practice_event e ON e.player=c.player AND e.chart=c.chart AND e.kind='play'
                  AND {practice_revision.current()}
                  AND e.observed_at>c.added_at AND COALESCE(e.occurred_at,e.interval_start)>=c.added_at
                  WHERE c.player=? GROUP BY c.chart""", (player,)).fetchall()
            self.assertEqual(bool(rows) and all(n for n, _ in rows), expected is not None)
            self.assertEqual(checklist_completion.bounds(tx, player), expected)
            return memories.finished_list(tx, player)

        with w.engine.ledger.transaction() as tx:
            self.assertIsNone(check())
            for n, chart in enumerate(songs):
                tx.execute("""INSERT INTO practice_checklist(player,chart,position,role,origin,added_at)
                              VALUES(?,?,?,'free','lab@0',?)""", (player, chart, n + 1, start))
            insert(songs[0], start, observed=start)
            insert(songs[1], start - 1, interval=True)
            self.assertIsNone(check())
            first = insert(songs[0], start)
            uncertain = insert(songs[1], start + 1, interval=True, duration=86400)
            self.assertEqual(check((start, start + 86401)), memories.Moment())
            later = insert(songs[1], start + 300)
            earlier = insert(songs[1], start + 30, observed=start + 800)
            self.assertEqual(check((start, start + 30)), memories.on_day(ANCHOR))
            insert(songs[1], start + 900, revision=earlier)
            self.assertEqual(check((start, start + 300)), memories.on_day(ANCHOR))
            insert(songs[1], start + 901, revision=later)
            self.assertEqual(check((start, start + 86401)), memories.Moment())
            insert(songs[1], start + 902, revision=uncertain)
            self.assertIsNone(check())
            insert(songs[0], start + 903, revision=first)
            self.assertIsNone(check())

    def test_observation_time_can_exclude_but_never_establish_a_later_attempt(self):
        w = self.setup_world(rows=1)
        self.ask()
        issued = w.now
        chart = 'song:1:course:4'
        scopes = defaultdict(list)
        for at in (issued - 20, issued, issued + 10):
            scopes[chart, at, 'one', 'wahlap', None].append(dict(facts=set()))
        with w.engine.ledger.transaction() as tx:
            for kind, lower, seen, binding in (
                    ('growth-crown', -10, 60, 'one'), ('growth-flag', 0, 0, 'one'),
                    ('growth-pb', 3, 9, 'one'), ('play', 8, 70, 'other'), ('play', 10, 90, 'one')):
                detail = json.dumps(dict(current_observation=dict(binding=binding, source='wahlap', rawChart=None)))
                tx.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                        occurred_at,interval_start,interval_end,spec,detail,observed_at)
                        VALUES(?,?,?,?,'lab','B',NULL,?,?,'{}',?,?)""",
                           (w.fx.player, chart, kind, str(seen), issued + lower, issued + seen, detail, issued + seen))
            practice_progress._practice_kinds(tx, w.fx.player, scopes)
        self.assertEqual([s[0]['facts'] for s in scopes.values()],
                         [{'play', 'growth-pb', 'growth-crown', 'growth-flag'}, {'play', 'growth-pb'}, set()])
