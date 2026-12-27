"""First-page history bounds must agree with replay, even when the clock is ambiguous."""
import unittest
from unittest.mock import patch

from experience import iso
import test_r2c_practice as practice
from taiko_bot.makina import chapter_evidence, continuous_history, memories
from taiko_bot.makina import achievements, memory_projection, memory_window, progress_buckets, progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK, monday

DAY = 86400


class ColdHistory(unittest.TestCase):
    setup_world = practice.Practice.setup_world
    ask = practice.Practice.ask
    sync = practice.Practice.sync
    sql = practice.Practice.sql
    scalar = practice.Practice.scalar

    def test_replay_never_infers_a_duplicate_from_a_hash_collision(self):
        w = self.setup_world(rows=3)
        self.ask()
        self.sync(1, 2, 3)
        self.ask()
        with w.engine.ledger.transaction() as conn:
            player, rules = w.fx.player, w.engine.rules
            # Import a second reference to the first play beyond two unrelated
            # pages. Live writers use unique keys, old archives can overlap.
            conn.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                            occurred_at,reward_week,spec,detail,observed_at)
                            SELECT player,chart,kind,'again',publication,grade,occurred_at,reward_week,
                            spec,detail,observed_at FROM practice_event WHERE player=? AND kind='play'
                            ORDER BY id LIMIT 1""", (player,))
            mark = progress_index._mark(conn, player)
            reference = achievements.progress(conn, player, rules)
            self.assertEqual(reference[0]['practice'], 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_event WHERE kind='play'").fetchone()[0], 4)
            args = conn, player, rules, mark
            with patch.object(progress_buckets, 'PlayPrefix', side_effect=AssertionError('unnecessary filter')):
                # Small archives and updates after an event retain the original lookup path.
                expected, groups = progress_index._advance(*args)
                self.assertEqual(progress_index.update(conn, player, rules), reference)
            for size in (1, 2, 3):
                with self.subTest(size=size), patch.object(progress_index, 'BATCH', size):
                    state, rebuilt = progress_index._advance(*args)
                    self.assertEqual((state, rebuilt.known), (expected, groups.known))
                    with patch.object(progress_buckets.PlayPrefix, '_bit', return_value=(0, 1)):
                        state, rebuilt = progress_index._advance(*args)
                        self.assertEqual((state, rebuilt.known), (expected, groups.known))
                        self.assertEqual(progress_index._result(state, rules), reference)

    def test_goal_without_play_still_checks_for_a_prior_specialist_fact(self):
        prefix = progress_buckets.PlayPrefix()
        pair = 'song:3:course:4', 'receipt'
        row = dict(chart=pair[0], publication=pair[1], kind='goal')

        def lookups():
            return list(progress_index._lookup_keys([row], prefix))

        row['behavior'] = 'specialist'
        self.assertEqual(lookups(), [pair])
        for behavior in ('discovery', 'replay'):
            row['behavior'] = behavior
            self.assertEqual(lookups(), [])
        prefix.add(pair)
        self.assertEqual(lookups(), [pair])

    def test_bound_account_without_events_starts_with_the_entire_play_prefix(self):
        w = self.setup_world(rows=5)
        self.ask()
        with w.engine.ledger.snapshot() as conn:
            cursor = progress_index._cursor(conn, w.fx.player)
            self.assertIsNone(cursor['last_event'])
        self.sync(1, 2, 3, 4, 5)
        with patch.object(progress_index, 'BATCH', 2), patch.object(
                progress_buckets, 'PlayPrefix', wraps=progress_buckets.PlayPrefix) as started:
            self.ask()
            started.assert_called_once()
            self.sync(1, 2, 3)
            self.ask()
            started.assert_called_once()
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))
            self.assertEqual(achievements.progress(conn, w.fx.player, w.engine.rules)[0]['practice'], 8)

    def ranks(self, before, *, full, need=('practice', 'score')):
        w = self.w
        with w.engine.ledger.snapshot() as conn:
            args = conn, w.fx.player, w.engine.rules
            window = memory_window.Window(conn, w.fx.player)
            original = dict(memories.practice_memories(*args, need))
            with (patch.object(window, 'first_window_end', return_value=before),
                  patch.object(continuous_history, 'records', wraps=continuous_history.records) as reads):
                actual = dict(memories._first_practices(*args, need, window))
            self.assertEqual([call.kwargs.get('earlier_than') for call in reads.call_args_list],
                             [before, None] if full else [before])
            self.assertEqual(actual, original)
            self.assertTrue(progress_index.audit(*args, deep=True))
            return actual

    def test_a_play_exactly_at_midnight_cannot_supply_a_missing_first_in_the_prefix(self):
        w = self.setup_world(rows=1, now=ANCHOR + DAY - 585)
        self.ask()
        self.sync(1)
        self.sync(1, high_score=885000)
        self.ask()
        midnight = ANCHOR + DAY
        self.assertEqual(w.now - 15, midnight)
        records = self.ranks(midnight, full=True)
        self.assertEqual(records['practice'].at, midnight - 300)
        self.assertEqual(records['score'].at, midnight)
        self.ranks(midnight + 1, full=False)

    def test_an_earlier_possible_pb_must_still_obscure_the_chart_after_a_late_exact_pb(self):
        self.setup_world(rows=3)
        self.ask()
        self.sync(1, high_score=935000, stage_cnt=11, seconds=WEEK)
        self.ask()
        cutoff = ANCHOR + 2 * DAY
        self.assertIsNone(self.ranks(cutoff, need=('score',), full=True)['score'].at)
        exact = ANCHOR + DAY
        self.sync(2, high_score=847000, update_datetime=iso(exact))
        self.sync(3, high_score=867000)
        self.ask()
        score = self.ranks(cutoff, need=('score',), full=False)['score']
        self.assertEqual((score.at, score.chart, score.bounds()[1]), (None, '', exact))

    def test_two_overlapping_hiroba_captures_cannot_be_assigned_to_midnight(self):
        w = self.setup_world(source='hiroba', rows=2, now=ANCHOR + DAY - 15)
        self.ask()
        self.sync(1, 2, seconds=90, high_score=930000)
        self.ask()
        self.ranks(ANCHOR + DAY, full=True)
        for proof in self.ranks(w.now, full=False).values():
            self.assertEqual((proof.at, proof.chart), (None, ''))
            self.assertLess(proof.bounds()[0], ANCHOR + DAY)
            self.assertGreater(proof.bounds()[1], ANCHOR + DAY)

    def test_bounded_read_keeps_distinct_days_and_skips_later_plays(self):
        w = self.setup_world(rows=1)
        self.ask()
        for i in range(4):
            self.sync(1, seconds=DAY if i else 300, high_score=845000 + 100 * i)
        with (patch.object(progress_index, 'DAY_LIMIT', 2), patch.object(progress_index, 'BATCH', 2),
              patch.object(continuous_history, 'records', wraps=continuous_history.records) as reads):
            self.ask()
            with w.engine.ledger.snapshot() as conn:
                end = memory_window.Window(conn, w.fx.player).first_window_end()
                self.assertEqual(end, ANCHOR + 2 * DAY)
                self.assertEqual([call.kwargs['earlier_than'] for call in reads.call_args_list
                                  if call.kwargs.get('earlier_than')], [end])
                rows = list(continuous_history.records(conn, w.fx.player, earlier_than=end))
                self.assertEqual([row['kind'] for row in rows], ['play', 'growth-pb'] * 2)
                self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))

    def test_a_repeated_action_keeps_separate_plays_and_months(self):
        february = monday('2027-02-01')
        w = self.setup_world(rows=2, now=february - 585)
        self.ask()
        self.sync(1)
        self.sync(1, 2)
        self.sync(2)
        self.ask()
        with (w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn,
              patch.object(chapter_evidence, 'specialty', wraps=chapter_evidence.specialty) as label):
            result = chapter_evidence.summarize(conn, grant, ANCHOR, february + DAY, w.now)
            self.assertEqual(label.call_count, 2)
            self.assertEqual((result['records'], result['charts']), (4, 2))
            self.assertEqual(result['months'], [[chapter_evidence.month_of(february - 1), 1],
                                                [chapter_evidence.month_of(february), 3]])
            self.assertEqual(result['weeks'], [[february - WEEK, 1, 1], [february, 3, 2]])
            self.assertEqual(result['directions'], [])

    def test_same_day_checklist_source_key_requires_an_isolated_first_clock(self):
        for mode in ('single', 'interval_first', 'multiple'):
            with self.subTest(mode=mode):
                w = self.setup_world(rows=1)
                self.ask()
                self.sync(1)
                self.ask()
                play = self.scalar("SELECT id FROM practice_event WHERE kind='play'")
                self.ask(f'makina 加入清单 自主 {play}')
                self.sync()
                if mode == 'interval_first':
                    self.sync(1, update_datetime=None)
                self.sync(1, stage_cnt=10 if mode == 'single' else 11)
                self.ask()
                with w.engine.ledger.snapshot() as conn:
                    at, item = conn.execute("SELECT occurred_at,item_id FROM growth_memory "
                                            "WHERE player=? AND kind='checklist'", (w.fx.player,)).fetchone()
                day = w.now - 15 if mode == 'single' else ANCHOR
                self.assertEqual((at, item), (None, f'day/{day}'))
                self.assertEqual(memory_projection.when(at, item), '2026-12-28')
