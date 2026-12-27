"""Offline R2.1 comparison against actual continuous settlement. Synthetic accounts only."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from legacy_fixture import seed_paid_week
from scripts.makina import simulate_bond as sim
from taiko_bot.makina import achievements, collection, memories
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.ledger import credit
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_bot.makina.service import settle_for_sheet
from taiko_bot.makina.views import level_progress
from taiko_bot.makina.weekly_budget import ensure_week

DAY = 86400
SCORE = dict(high_score=970000, best_score_rank=5, full_combo_cnt=1, crown='gold')


class BondCurve(unittest.TestCase):
    def test_boundaries_overlap_and_cap(self):
        for charts in range(16):
            for kinds in range(1, 6):
                for long in (False, True):
                    with self.subTest(charts=charts, kinds=kinds, long=long):
                        expected = 0 if not charts else 1 if charts < 3 else 2 if charts < 6 else 3
                        if charts and (kinds >= 3 or long):
                            expected += 1
                        self.assertEqual(sim.Practice(charts, kinds, kinds, long).proposed(), expected)
        self.assertEqual([sim._waits(n, sim.THRESHOLDS) for n in range(1, 5)],
                         ['3 / 28 / 145', '2 / 14 / 73', '1 / 10 / 49', '1 / 7 / 37'])

    def test_threshold_reclassification_only_changes_bond_level(self):
        live = load_rules()
        proposed = dict(live, bond_thresholds=sim.THRESHOLDS)
        self.assertEqual(sim.THRESHOLDS, (0, 3, 8, 16, 28, 44, 64, 88, 115, 145))
        promoted = set()
        for points in (*range(146), 208, 10000):
            totals = dict(exp=8410, bond=points)
            old, new = (level_progress(totals, rules) for rules in (live, proposed))
            self.assertEqual((old['level'], new['level']), (30, 30))
            self.assertIn(new['bond_level'] - old['bond_level'], (0, 1))
            if new['bond_level'] > old['bond_level']:
                promoted.add(points)
        self.assertEqual(len(promoted), 38)
        self.assertEqual(sim.THRESHOLDS[-1], live['bond_thresholds'][-1])

    def test_review_tables_reproduce_without_an_account_or_runtime(self):
        report = Path(__file__).resolve().parents[2] / 'reports/makina/r2-bond.md'
        self.assertIn(sim.tables(), report.read_text(encoding='utf-8'))
        with patch.dict(os.environ, {'TAIKO_DA2_RUN_ID': 'disabled-in-simulation'}):
            with self.assertRaises(RuntimeError):
                sim.tables()


class BondReplay(unittest.TestCase):
    def world(self, *, rules=None, **options):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        w = self.w = World(scratch.name, spare=True, **options)
        self.start, self.week = w.now, week_start(w.now)
        if rules:
            w.engine = GrowthEngine(w.path, rules=rules)
        self.settle()
        return w

    def settle(self):
        w = self.w
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def play(self, songs, *, at=None, **values):
        w = self.w
        w.now += 120
        for row in w.rows:
            if row['song_no'] in songs:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                           update_datetime=iso(at if at is not None else w.now - 20), **values)
        w.publish(w.now - 5)
        w.fx.offer(World.pool(spare=True))
        self.settle()

    def observed(self, week=None):
        w = self.w
        with w.engine.ledger.snapshot() as conn:
            stamp = self.week if week is None else week
            self.assertIsNone(sim.observe(conn, 'unrelated', stamp))
            return sim.observe(conn, w.fx.player, stamp)

    def close_week(self, week=None):
        """Cross the frozen grace deadline, settle twice and compare to actual payouts."""
        before = self.observed(week)
        self.w.now = max(self.w.now, before.grace_end)
        self.settle()
        self.settle()
        after = self.observed(week)
        self.assertEqual(before.facts, after.facts)
        # The simulator's current column always describes the historical rule.
        due = before.current
        if before.week >= ANCHOR:
            due = min(4, max(due, before.facts.proposed()))
        self.assertEqual(due, after.paid)
        return after

    def test_actual_engine_sparse_and_multidirectional_weeks(self):
        for songs, updates, directions, old, new in (
                (set(), {}, 0, 0, 0), ({2}, {}, 1, 0, 1),
                ({1, 2, 3}, {}, 1, 0, 2), ({1, 2, 3, 4, 5, 7}, {}, 1, 0, 3),
                ({6}, SCORE, 4, 3, 2), ({6, 19}, SCORE, 5, 4, 2),
                ({2, 6, 19}, SCORE, 5, 4, 3), ({1, 2, 3, 4, 6}, SCORE, 4, 3, 3),
                ({1, 2, 3, 4, 5, 7}, SCORE, 3, 2, 4),
                ({1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 19}, SCORE, 5, 4, 4)):
            with self.subTest(songs=songs):
                self.world()
                if songs:
                    self.play(songs, **updates)
                comparison = self.close_week()
                self.assertEqual(comparison.facts, sim.Practice(len(songs), directions, directions))
                self.assertEqual((comparison.paid, comparison.facts.proposed()), (old, new))
                # Even when a hypothetical week would have paid less, nothing is clawed back.
                self.assertEqual(comparison.additional(now=self.w.now, first_week=self.week), max(0, new - old))

    def test_repeat_and_overflow_change_directions_only_in_the_full_fact_variant(self):
        self.world()
        self.play({2})
        self.play({2}, **SCORE)
        repeat = self.close_week()
        self.assertEqual(repeat.facts, sim.Practice(1, 1, 3))
        self.assertEqual((repeat.facts.proposed(), repeat.facts.proposed(credited_only=True)), (2, 1))
        self.world()
        self.play({1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16})
        self.play({18}, high_score=850000)
        overflow = self.close_week()
        self.assertEqual(overflow.facts, sim.Practice(13, 2, 3))
        self.assertEqual((overflow.facts.proposed(), overflow.facts.proposed(credited_only=True)), (4, 3))

    def test_late_growth_without_a_new_slot_can_change_the_proposal_by_one(self):
        w = self.world()
        self.play({1, 2, 3, 4, 5, 7})
        initial = self.close_week()
        self.assertEqual(initial.facts.proposed(), 3)
        self.play({2}, at=self.week + WEEK - 30, **SCORE)
        updated = self.observed()
        self.assertEqual(updated.facts, sim.Practice(6, 1, 3))
        self.assertEqual((updated.paid, updated.facts.proposed(), updated.facts.proposed(credited_only=True)), (0, 4, 3))
        self.assertEqual(updated.additional(first_week=self.week, now=w.now, previous_total=3), 1)
        self.assertEqual(updated.additional(first_week=self.week, now=w.now, previous_total=4), 0)

    def test_cutover_preserves_frozen_rules_and_late_original_week(self):
        w = self.world(rules=dict(load_rules(), bond_by_behavior_count=[0, 0, 2, 2, 3, 4]))
        w.engine = GrowthEngine(w.path)  # the following week's live policy would give just one
        cutoff = self.week + WEEK
        w.now = cutoff + 3600
        self.play({2}, at=cutoff - 60, high_score=905000)
        before = self.observed()
        self.assertEqual(before.paid, 0)
        with self.assertRaises(ValueError):
            before.additional(first_week=cutoff + 1, now=w.now)
        self.assertEqual(before.additional(first_week=cutoff, now=before.grace_end - 1), 0)
        self.assertEqual(before.additional(first_week=cutoff, now=before.grace_end), 2)
        self.assertEqual(self.close_week().paid, 2)
        self.assertEqual(self.observed().additional(first_week=cutoff, now=w.now), 0)
        self.play({2})
        current = self.close_week(cutoff)
        self.assertEqual((current.paid, current.additional(first_week=cutoff, now=w.now)), (0, 1))
        self.assertEqual(self.observed().paid, 2)

    def test_late_facts_only_top_up_the_shortfall_once(self):
        w = self.world()
        self.play({2})
        first = self.close_week()
        total = first.additional(first_week=self.week, now=w.now)
        self.assertEqual(total, 1)
        self.play({10, 12}, at=self.week + WEEK - 60)
        updated = self.observed()
        self.assertEqual(updated.facts.charts, 3)
        top_up = updated.additional(first_week=self.week, now=w.now, previous_total=total)
        self.assertEqual(top_up, 1)
        self.assertEqual(updated.additional(first_week=self.week, now=w.now, previous_total=total + top_up), 0)
        self.assertEqual(self.observed(self.week + WEEK).facts.charts, 0)
        self.assertEqual(w.engine.rebuild(w.fx.player)['bond'], 0)

    def test_true_delivery_age_late_observation_and_later_gold(self):
        for week in (ANCHOR - WEEK, ANCHOR):
            for offset, long in ((-1, False), (0, True)):
                with self.subTest(week=week, offset=offset):
                    w = self.world(start=week - 27 * DAY + 10 * 3600)
                    at = self.start + 30 * DAY + offset
                    self.assertEqual(week_start(at), week)
                    w.now = at + WEEK
                    self.play({2}, at=at, high_score=905000)
                    first = self.close_week(week)
                    self.assertEqual(first.facts, sim.Practice(1, 2, 2, long))
                    self.assertEqual(first.facts.proposed(), 1 + long)
                    self.assertEqual(first.current, 1)
                    self.assertEqual(first.paid, 1 + int(week == ANCHOR and long))
                    self.play({2}, high_score=960000)
                    self.assertFalse(self.observed(week_start(w.now)).facts.long_challenge)
                    self.assertEqual(self.observed(week).paid, first.paid)
                    with w.engine.ledger.snapshot() as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_event WHERE kind='gold'").fetchone()[0], 1)

    def test_several_long_targets_and_three_directions_share_one_point(self):
        for week, paid in ((ANCHOR - WEEK, 2), (ANCHOR, 4)):
            with self.subTest(week=week):
                w = self.world(start=week - 27 * DAY + 10 * 3600)
                w.now += 30 * DAY
                self.play({1, 2, 3, 4, 5, 7}, **SCORE)
                self.assertEqual(week_start(w.now), week)
                after = self.close_week(week)
                self.assertEqual(after.facts, sim.Practice(6, 3, 3, True))
                self.assertEqual(after.facts.proposed(), 4)
                self.assertEqual((after.current, after.paid), (2, paid))

    def test_undated_standing_and_cross_week_intervals_cannot_select_a_week(self):
        w = self.world()
        w.now += 31 * DAY
        self.play({2}, at=w.now + DAY, high_score=905000)
        with w.engine.ledger.snapshot() as conn:
            self.assertTrue(conn.execute("SELECT 1 FROM practice_event WHERE kind='goal' AND reward_week IS NULL").fetchone())
        self.assertEqual(self.observed(week_start(w.now)).facts, sim.Practice(0, 0, 0))
        w = self.world(source='hiroba')
        w.now = self.week + 6 * WEEK - 60
        w.publish(w.now - 5)
        self.settle()
        self.play({2}, high_score=905000)
        for week in (week_start(w.now), week_start(w.now) - WEEK):
            self.assertEqual(self.observed(week).facts, sim.Practice(0, 0, 0))

    def legacy_week(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        w = self.w = World(scratch.name, delivered=False)
        self.week = week_start(w.now)
        seed_paid_week(w, tiers=5)
        self.settle()
        return w

    def test_imported_legacy_slot_does_not_create_a_practice(self):
        w = self.legacy_week()
        self.assertEqual(self.close_week().facts, sim.Practice(0, 0, 0))
        self.assertEqual(w.engine.rebuild(w.fx.player), dict(exp=100, sand=80, bond=0))

    def test_new_verified_replay_does_not_lose_attendance_to_a_legacy_slot(self):
        w = self.legacy_week()
        with w.engine.ledger.snapshot() as conn:
            chart = conn.execute("SELECT chart FROM weekly_reward_opportunity").fetchone()[0]
        w.deliver()
        self.settle()
        self.play({int(chart.split(':')[1])})
        after = self.close_week()
        self.assertEqual(after.facts, sim.Practice(1, 0, 1))
        self.assertEqual((after.paid, after.facts.proposed()), (0, 1))
        self.assertEqual(w.engine.rebuild(w.fx.player), dict(exp=100, sand=80, bond=0))

    def test_break_then_active_goal_table_no_effect_on_paid_assets(self):
        w = self.world()
        self.play({6}, **SCORE)
        self.close_week()
        before = w.engine.rebuild(w.fx.player)
        w.now += 8 * WEEK
        self.settle()
        self.assertEqual(w.engine.rebuild(w.fx.player), before)
        self.assertEqual(self.observed(week_start(w.now)).facts.proposed(), 0)
        self.play({2, 10, 12}, **SCORE)
        week = week_start(w.now)
        with w.engine.ledger.snapshot() as conn:
            kinds = {r[0] for r in conn.execute("SELECT kind FROM reward WHERE week=?", (week,))}
            self.assertLessEqual({'GoalReward', 'WeeklyTier', 'WeeklyExtra'}, kinds)
            self.assertTrue(sim.observe(conn, w.fx.player, week).facts.long_challenge)
            paid = conn.execute("SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward").fetchone()
            self.assertEqual(tuple(paid), tuple(conn.execute("SELECT exp,sand,bond FROM profile").fetchone()))
            self.assertEqual(paid[2], before['bond'])


class ExistingRights(unittest.TestCase):
    def seed(self, conn, w, grant, rules, points, exp):
        player, week = w.fx.player, week_start(w.now)
        # Nine synthetic opening balances. No candidate payout or practice facts.
        for index in range(9):
            prior = week - (index + 1) * WEEK
            ensure_week(conn, grant, prior, w.now, rules, w.engine.policy)
            credit(conn, player, dict(week=prior), rules, 'Fixture', 'opening', w.now, '', '',
                   exp=140 if index else exp - 8 * 140, bond=min(4, max(0, points - index * 4)), sand=10)
        achievements.reconcile(conn, player, week, w.now, rules, legacy=True)
        for verb, outcome in [('quote', 'confirm'), ('purchase', 'purchased'), ('equip', 'equipped')]:
            self.assertEqual(collection.act(conn, player, verb, 1, w.now), outcome)
        memories.remember_equipped(conn, player, w.now)

    def check_transition(self, conn, w, candidate, expected):
        def rows(table):
            return set(map(tuple, conn.execute(f'SELECT * FROM {table}')))

        player, week = w.fx.player, week_start(w.now)
        immutable = ('cycle', 'reward', 'purchase', 'profile', 'equipped_title', 'growth_memory')
        before = {table: rows(table) for table in immutable}
        held, unlocked = rows('inventory_entitlement'), rows('achievement_unlock')
        for attempt in range(2):
            _, _, added = achievements.reconcile(conn, player, week, w.now + attempt, candidate, legacy=False)
            self.assertEqual(set(added), expected if not attempt else set())
        self.assertEqual({table: rows(table) for table in immutable}, before)
        self.assertLessEqual(unlocked, rows('achievement_unlock'))
        self.assertLessEqual(held, rows('inventory_entitlement'))
        self.assertEqual(len(rows('inventory_entitlement') - held), int('companion_2' in expected))
        self.assertEqual(collection.available_sand(conn, player), 30)

    def test_lower_threshold_reconciles_actual_achievements_and_inventory_only_once(self):
        rules = load_rules()
        candidate = dict(rules, bond_thresholds=sim.THRESHOLDS)
        cases = [(27, 1260, set()), (28, 1259, {'bond_level_5'}),
                 (28, 1260, {'bond_level_5', 'companion_2'}), (35, 1260, set())]
        for points, exp, expected in cases:
            with self.subTest(points=points, exp=exp), tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as path:
                w = World(path, empty=True)
                with w.fx.reader.grant(w.fx.actor) as grant:
                    w.engine.execute(grant, now=w.now, validate=grant.verify, page_name='羁绊')
                    with w.engine.ledger.transaction() as conn:
                        self.seed(conn, w, grant, rules, points, exp)
                        self.check_transition(conn, w, candidate, expected)
                        inventory, equipped = collection.holdings(conn, w.fx.player)
                        self.assertEqual(equipped, 'first_explorer')
                        self.assertEqual('lasting_partner' in inventory, points >= 28 and exp >= 1260)
        self.assertEqual(load_rules(), rules)
