"""R2.2 projections over the real delivery, Publication and settlement boundaries."""
from datetime import datetime
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_bot.makina.service import settle_for_sheet
from taiko_bot.makina.shared_experience import long_challenges, long_days, recent
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.makina.shared_experience_query import _FACTS
from taiko_bot.makina.weekly_budget import week_value
from taiko_store.publication import PublicationStore

DAY = 86400
CHART = 'song:2:course:4'


def stamp(local):
    return int(datetime.fromisoformat(local + '+08:00').timestamp())


class SharedExperienceTests(unittest.TestCase):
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

    def page(self, **kwargs):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return recent(conn, grant, w.now, **kwargs)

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
        row.update(stage_cnt=row['stage_cnt'] + delta, high_score=score,
                   update_datetime=iso(at) if clock else None, **extra)
        w.publish(w.now - 5)
        if settle:
            self.settle()

    def long(self, week):
        with self.w.engine.ledger.snapshot() as conn:
            return long_challenges(conn, self.w.fx.player, week)

    def test_no_shared_claims_from_legacy_scores_or_an_unsent_recommendation(self):
        w = self.world(delivered=False, veteran=True)
        self.assertEqual(self.page(enrich=True), ())
        w.play()
        self.settle()
        self.assertEqual(self.page(), ())

    def test_30_elapsed_days_one_frozen_target_through_rotation_and_repeated_reads(self):
        w = self.world()
        self.advance(self.start + 2 * WEEK, deliver=True)
        self.advance(self.start + 4 * WEEK, deliver=True)
        at = self.start + 30 * DAY
        self.play(940000, at=at, delay=2 * WEEK)
        item, = self.page()
        self.assertEqual((item.kind, item.chart, item.long_days, item.occurred_at, item.reward_week),
                         ('long_goal', CHART, 30, at, week_start(at)))
        self.assertTrue(item.gold and item.goal)
        self.assertIn('终于等到这一天', item.labels)
        self.assertEqual(self.long(week_start(at)), (item.target_id,))
        self.assertEqual(self.long(week_start(w.now)), ())
        with w.engine.ledger.snapshot() as conn:
            rewards = list(conn.execute('SELECT * FROM reward'))
            deliveries = conn.execute('SELECT COUNT(*) FROM practice_target_exposure WHERE target=?',
                                      (item.target_id,)).fetchone()[0]
            self.assertGreaterEqual(deliveries, 3)
        self.settle()
        self.assertEqual(self.page(), (item,))
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(rewards, list(conn.execute('SELECT * FROM reward')))

    def test_late_confirmation_and_later_gold_never_age_the_original_pass(self):
        self.world()
        at = self.start + 30 * DAY - 1
        self.play(900000, at=at, delay=WEEK)
        passed, = self.page()
        self.assertEqual((passed.goal, passed.gold, passed.long_days), (True, False, None))
        self.play(940000)
        upgrade, previous = self.page()
        self.assertEqual(previous, passed)
        self.assertEqual((upgrade.kind, upgrade.target_id, upgrade.goal, upgrade.gold, upgrade.long_days),
                         ('gold', passed.target_id, False, True, None))
        self.assertFalse(set(passed.keys) & set(upgrade.keys))
        self.assertFalse(self.long(week_start(at)) or self.long(week_start(self.w.now)))

    def test_pb_plus_100_and_repeated_progress_need_independent_transitions(self):
        self.world()
        self.play(820100)
        item, = self.page(enrich=True)
        self.assertEqual((item.kind, item.pb_delta, item.pb_before, item.pb_after),
                         ('pb', 100, 820000, 820100))
        self.assertEqual(item.labels, {'再次超越'})
        self.assertEqual((item.progress_count, item.previous_gap, item.gap), (1, 80000, 79900))
        self.play(820100)
        self.assertNotIn('一次次靠近', self.page(enrich=True)[0].labels)
        self.play(898800)
        closer = self.page(enrich=True)[0]
        self.assertEqual((closer.progress_count, closer.previous_gap, closer.gap), (2, 79900, 1200))
        self.assertEqual(closer.progress_target_id, item.progress_target_id)
        self.assertIn('一次次靠近', closer.labels)
        self.assertTrue(closer.support_ids)
        self.assertEqual(closer, self.page(enrich=True)[0])

    def test_first_badge_requires_confirmed_zero_and_actual_grade(self):
        self.world()
        self.play(975000, song=19, best_score_rank=5, full_combo_cnt=1, clear_cnt=1)
        first, = self.page()
        self.assertTrue(first.gold and first.first_play)
        self.assertEqual((first.crown, first.priority, first.pb_delta), ('full_combo', 100, None))
        self.assertEqual(first.labels, {'从初见到全连', '一鸣惊人'})
        self.play(975100, song=19)
        later = self.page()[0]
        self.assertFalse(later.first_play)
        self.assertEqual(later.labels, {'再次超越'})

    def test_six_calendar_months_distinct_weeks_and_shanghai_anniversary(self):
        w = self.world()
        at = stamp('2026-12-01T23:59:00')
        self.play(820100, at=at)
        self.play(820200, at=stamp('2027-06-01T23:58:59'))
        earlier = self.page(enrich=True)[0]
        self.assertEqual(earlier.recorded_weeks, 2)
        self.assertIn('熟悉的旋律', earlier.labels)
        self.assertNotIn('久别重逢', earlier.labels)
        self.play(820300, at=stamp('2027-06-02T00:00:00'))
        self.assertIn('久别重逢', self.page(enrich=True)[0].labels)
        w.now = stamp('2027-12-01T00:00:00')
        self.assertIn('历史上的今天', self.page()[-1].labels)
        w.now += DAY
        self.assertNotIn('历史上的今天', self.page()[-1].labels)

    def test_multi_play_across_week_or_30_day_line_cannot_borrow_the_last_play_clock(self):
        w = self.world()
        lower = self.start + 29 * DAY
        self.advance(lower + 5)
        at = self.start + 35 * DAY
        self.play(945000, delta=2, at=at)
        item, = self.page()
        self.assertTrue(item.gold and item.goal)
        self.assertEqual((item.occurred_at, item.reward_week, item.interval_start, item.long_days),
                         (None, None, lower, None))
        self.assertFalse(self.long(week_start(at)))
        w.now = stamp('2028-01-05T10:00:00')
        self.assertNotIn('历史上的今天', self.page()[0].labels)

    def test_same_week_interval_can_prove_a_lower_bound_never_a_date(self):
        self.world()
        lower = self.start + 30 * DAY
        self.advance(lower + 5)
        self.play(945000, delta=2, at=lower + DAY)
        item, = self.page()
        self.assertEqual((item.kind, item.occurred_at, item.long_days, item.interval_start),
                         ('long_goal', None, 30, lower))
        self.assertEqual(self.long(week_start(lower)), (item.target_id,))

    def test_aggregate_training_does_not_imply_the_first_play_was_on_day_31(self):
        self.world()
        at = self.start + 31 * DAY
        self.play(820000, song=6, delta=2, at=at)
        item, = self.page()
        self.assertEqual((item.goal, item.long_days, item.occurred_at), (True, None, None))
        self.assertFalse(self.long(week_start(at)))

    def test_hiroba_uses_a_fresh_interval_even_at_anniversary(self):
        self.world(source='hiroba')
        self.advance(self.start + 31 * DAY)
        self.play(945000)
        item, = self.page()
        self.assertEqual((item.occurred_at, item.long_days, item.kind), (None, 30, 'long_goal'))
        self.assertEqual(self.long(item.reward_week), (item.target_id,))

    def test_standing_without_clock_is_only_a_completion(self):
        self.world()
        self.play(910000, at=self.start + 40 * DAY, clock=False)
        item, = self.page()
        self.assertTrue(item.goal)
        self.assertEqual((item.occurred_at, item.interval_start, item.long_days, item.reward_week,
                          item.recorded_weeks), (None, None, None, None, 0))

    def test_gap_fill_unifies_a_goal_and_its_newly_located_breakthrough(self):
        w = self.world()
        self.play(910000, settle=False)
        first_play = w.now - 20
        self.play(910000, settle=False)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.settle()
        before, = self.page()
        self.assertIsNone(before.occurred_at)
        self.advance(w.now + 120)
        repaired, = self.page()
        self.assertEqual((repaired.key, repaired.target_id, repaired.occurred_at),
                         (before.key, before.target_id, first_play))
        self.assertLess(set(before.event_ids), set(repaired.event_ids))
        self.assertLessEqual(set(before.keys), set(repaired.keys))
        narrow, = self.page(limit=1)
        self.assertEqual((narrow.key, narrow.pb_delta), (repaired.key, repaired.pb_delta))
        self.assertFalse(self.page(limit=1, before=narrow.cursor))

    def test_many_events_per_publication_merge_by_chart_and_seek_without_repeating(self):
        w = self.world()
        w.play()
        self.settle()
        entries = self.page()
        self.assertEqual(len({e.chart for e in entries}), 9)
        self.assertEqual(len(entries), 9)
        self.assertTrue(all(len(item.event_ids) > 2 and item.key == item.keys[0] for item in entries))
        page = self.page(limit=4)
        older = self.page(limit=5, before=page[-1].cursor)
        self.assertEqual(page + older, entries)
        self.assertFalse(self.page(before=entries[-1].cursor))

    def test_binding_change_chart_ambiguity_and_shelf_removal_cannot_reveal_old_facts(self):
        w = self.world()
        self.play(940000)
        self.assertTrue(self.page())
        original = w.fx.state.records
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        self.assertFalse(self.page())
        w.fx.state.records = original
        w.fx.set_offered(2, False)
        self.assertFalse(self.page())
        w.fx.set_offered(2, True)
        w.rows.append(dict(w.rows[1]))
        w.publish(w.now)
        self.assertFalse(self.page())

    def test_invalid_evidence_is_dropped_even_if_the_goal_is_marked_complete(self):
        w = self.world()
        self.play(940000)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            row = dict(conn.execute(_FACTS + "e.kind='goal' AND e.target_id=1", (w.fx.player,)).fetchone())
            self.assertTrue(verify(row, grant=grant, now=w.now))
            detail = json.loads(row['detail'])
            invalid = [dict(player='another'), dict(sent_at=None), dict(sync_reason='identity contract changed'),
                       dict(sent_action='not shown'), dict(legacy_id=5), dict(event_key=''), dict(baseline='{}'),
                       dict(initial_id=-1), dict(publication='foreign'), dict(grade='B'), dict(occurred_at=w.now),
                       dict(detail='{'), dict(detail=json.dumps(dict(detail, goal_baseline=None)))]
            for mutation in invalid:
                with self.subTest(fields=tuple(mutation)):
                    self.assertIsNone(verify(dict(row, **mutation), grant=grant, now=w.now))
            for fields in (dict(batchId=''), dict(target=880000), dict(sequence=99), dict(module='flag')):
                spec = json.loads(row['spec'])
                spec['action'].update(fields)
                bad = json.dumps(spec)
                with self.subTest(card=fields):
                    self.assertIsNone(verify(dict(row, spec=bad, frozen=bad), grant=grant, now=w.now))

    def test_budget_exhaustion_preserves_a_subsequent_pb_without_inventing_a_reward(self):
        w = self.world(spare=True)
        w.play()
        self.settle()
        with w.engine.ledger.snapshot() as conn:
            paid = list(conn.execute('SELECT * FROM reward ORDER BY id'))
            policy, used, _ = week_value(conn, w.fx.player, week_start(w.now))
            self.assertEqual(used, policy.opportunities)
        self.play(970100)
        newest = self.page()[0]
        self.assertEqual((newest.kind, newest.pb_delta, newest.goal, newest.gold), ('pb', 100, False, False))
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(paid, list(conn.execute('SELECT * FROM reward ORDER BY id')))

    def test_time_bounds_do_not_count_a_date_only_or_open_ended_lower_bound(self):
        start = stamp('2026-12-01T10:00:00')
        end = start + 30 * DAY
        self.assertEqual(long_days(start, end, None, None), 30)
        self.assertEqual(long_days(start, None, end, end + 2 * DAY), 30)
        for values in ((start, True, None, None), (None, end, None, None), (start, end - 1, None, None),
                       (start, end, None, end - 1),
                       (start, None, None, end), (start, None, end, end), (start, None, end, end - 1)):
            self.assertIsNone(long_days(*values))

    def test_expired_grant_cannot_be_reused_for_a_page(self):
        w = self.world()
        self.play(940000)
        with w.fx.reader.grant(w.fx.actor) as stale:
            stale.verify()
        with w.engine.ledger.snapshot() as conn, self.assertRaises(PermissionError):
            recent(conn, stale, w.now)

    def test_crown_for_a_different_goal_is_not_mistaken_for_a_long_fc_target(self):
        self.world()
        self.play(945000, full_combo_cnt=1, at=self.start + 31 * DAY)
        item, = self.page()
        self.assertEqual((item.kind, item.crown, item.goal_kind), ('long_goal', 'full_combo', 'stable_pb'))
        self.play(945000, full_combo_cnt=1, song=8)
        crown = self.page()[0]
        self.assertEqual((crown.kind, crown.goal_kind), ('long_goal', 'full_combo'))

    def test_a_later_gold_needs_a_valid_earlier_pass_on_the_same_target(self):
        w = self.world()
        self.play(905000)
        self.play(945000)
        with w.engine.ledger.snapshot() as conn:
            row = dict(conn.execute(_FACTS + "e.kind='gold'", (w.fx.player,)).fetchone())
            self.assertIsNone(verify(row))
            reward = dict(conn.execute(_FACTS + "e.id=?", (w.fx.player, row['initial_id'])).fetchone())
            self.assertIsNotNone(verify(row, initial=verify(reward)))
            self.assertIsNone(verify(row, initial=verify(dict(reward, sync_reason='missing'))))

    def test_last_eight_seek_is_bounded_on_a_long_single_chart_history(self):
        w = self.world()
        w.play()
        self.settle()

        def sample():
            with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
                queries, steps = [], []
                conn.set_trace_callback(queries.append)
                conn.set_progress_handler(lambda: steps.append(1), 100)
                rows = recent(conn, grant, w.now, limit=8)
                self.assertEqual(len(queries), 2)
                return rows, len(steps)

        small, baseline = sample()
        self.assertEqual(len(small), 8)
        with w.engine.ledger.transaction() as conn:
            # Unrelated historical rows should never be decoded or traversed.
            conn.executemany("INSERT INTO practice_event(id,player,chart,kind,event_key,publication,"
                             "grade,spec,detail,observed_at) VALUES (?,?,?,'play',?,?,'A','{}','{}',?)",
                             ((-i, w.fx.player, CHART, f'old{i}', f'old{i}', w.now-i) for i in range(1, 4097)))
        large, expanded = sample()
        self.assertEqual(small, large)
        self.assertLess(expanded, baseline * 3)

    def test_switch_to_other_selected_identity_cannot_reuse_a_celebration(self):
        w = self.world()
        self.play(940000)
        original = self.page()
        self.assertTrue(original)
        bindings = w.fx.state.records
        guest = '20002'
        source = PublicationStore(w.fx.userdata, guest)
        with source.exclusive():
            current = dict(w.fx.current, _meta=dict(w.fx.current['_meta'], source_account=guest))
            source.commit({'current': json.dumps(current).encode()})
        w.fx.state.records = [(2, w.fx.actor, guest, 1, 1, w.fx.source, 0)]
        self.assertEqual(self.page(enrich=True), ())
        w.fx.state.records = bindings
        self.assertEqual(self.page(), original)

    def test_different_scores_overlapping_the_threshold_do_not_duplicate_a_crown(self):
        w = self.world()
        self.play(850000, song=8, full_combo_cnt=1, settle=False)
        self.play(860000, song=8, full_combo_cnt=1, settle=False)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.settle()
        first, = self.page()
        self.assertEqual((first.goal_kind, first.crown, first.occurred_at), ('full_combo', 'full_combo', None))
        self.advance(w.now + 120)
        later, fc = self.page()
        self.assertEqual((fc.key, fc.crown, fc.pb_after), (first.key, 'full_combo', 850000))
        self.assertEqual((later.kind, later.crown, later.pb_after), ('pb', None, 860000))
        self.assertFalse(set(fc.keys) & set(later.keys))
        self.assertEqual(self.page(limit=1), (later,))
        self.assertEqual(self.page(limit=1, before=later.cursor), (fc,))

    def test_delayed_gold_cannot_borrow_an_earlier_fc_date_or_repeat_a_displayed_milestone(self):
        for score in (850000, 950000):
            with self.subTest(first_score=score):
                self.delayed_grade_change(score)

    def delayed_grade_change(self, score):
        w = self.world()
        self.play(score, song=8, full_combo_cnt=1, best_score_rank=5, settle=False)
        earlier = w.now - 20
        self.play(950000, song=8, full_combo_cnt=1, best_score_rank=7, settle=False)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.settle()
        original, = self.page()
        self.assertTrue(original.gold)
        self.advance(w.now + 120)
        gold, crown = self.page()
        self.assertEqual((gold.kind, gold.occurred_at, gold.crown, gold.pb_after),
                         ('gold', None, None, 950000 if score < 950000 else None))
        self.assertEqual((crown.gold, crown.occurred_at, crown.crown, crown.pb_after),
                         (False, earlier, 'full_combo', score))
        self.assertFalse(set(gold.keys) & set(crown.keys))
        self.assertTrue(set(original.keys) & set(gold.keys))
        self.assertTrue(set(original.keys) & set(crown.keys))
        self.assertEqual(self.page(limit=1), (gold,))
        self.assertEqual(self.page(limit=1, before=gold.cursor), (crown,))
