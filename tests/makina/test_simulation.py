"""Numerical, provenance-fixture and balance contracts in the offline experiment."""
import unittest

from scripts.makina.cohorts import load_scenarios, simulate_player
from scripts.makina.metrics import percentile, player_economy, thresholds
from scripts.makina.rules import Task, evaluate_week, load_rules


class SimulationContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.scenarios = load_scenarios()

    def path(self, profile, member=0, **overrides):
        return list(simulate_player(self.rules, self.scenarios | overrides, profile, member))

    def test_unknown_crown_transition_cannot_unlock_a_tier(self):
        for task in (Task('crown', 'c', 'milestone', after=3),
                     Task('crown', 'c', 'milestone', 1, None),
                     Task('crown', 'c', 'milestone', 2, 1)):
            seen = {}
            row = evaluate_week(self.rules, [task], [task], seen)
            self.assertEqual((row['raw_cap'], row['raw_earned'], seen), (0, 0, {}))

    def test_baseline_rewards_not_conflated_with_goals(self):
        tasks = [Task('specialist', str(i), 'progress') for i in range(2)]
        result = evaluate_week(self.rules, tasks, [], {})
        self.assertEqual((result['raw_cap'], result['raw_earned'], result['bond']), (14, 0, 0))

    def test_same_seed_and_independent_paths(self):
        runs = self.path('regular')
        self.assertNotEqual(runs, self.path('regular', 1))
        self.assertEqual(runs, self.path('regular'))
        for horizon in self.scenarios['horizons'][:-1]:
            self.assertEqual(runs[:horizon], self.path('regular', horizons=[horizon]))

    def test_unqualified_sources_and_hiroba_exploration(self):
        unknown = self.path('regular', unverified_source_probability=1.0)
        self.assertTrue(all(not row['active_categories'] and row['raw_earned'] == 0 for row in unknown))
        bounded = self.path('regular', unverified_source_probability=0.0, hiroba_share_of_verified_weeks=1.0)
        self.assertTrue(all('discovery' not in row['active_categories'] for row in bounded))
        self.assertTrue(any(row['raw_earned'] > 0 for row in bounded))

    def test_system_delisting_adjusts_the_remaining_budget(self):
        path = self.path('active', delist_probability_per_issued_chart_week=1.0)
        self.assertTrue(any(sum(row['issued'].values()) > 0 for row in path))
        for row in path:
            self.assertEqual(row['issued'], row['invalid'])
            self.assertEqual(row['raw_cap'], 0)
            self.assertEqual(row['valid_categories'], [])
            self.assertEqual((row['raw_earned'], row['bond'], row['exp'], row['sand']), (0, 0, 0, 0))

    def test_replay_differential_and_offline_assets(self):
        optimizer = self.path('optimizer')
        self.assertGreater(sum(row['abuse_attempts'] for row in optimizer), 0)
        self.assertTrue(all(row['abuse_gain'] == 0 for row in optimizer))
        path = self.path('returning')
        first, last = self.scenarios['profiles']['returning']['offline_weeks_inclusive']
        self.assertEqual([r['week'] for r in path if r['offline']], list(range(first, last + 1)))
        self.assertEqual(last - first + 1, 8)
        _, assets, checks = player_economy(path, self.rules, [first - 1, last], thresholds(self.rules))
        self.assertEqual(assets[first - 1], assets[last])
        self.assertEqual((checks['offline_losses'], checks['offline_changed']), (0, 0))
        self.assertTrue(any(row['raw_earned'] > 0 for row in path[last:]))

    def test_purchase_conservation_and_censoring(self):
        self.assertIsNone(percentile([3, None, None], 50))
        self.assertEqual(percentile([2, None, 4], 50), 4)
        prices = sorted(item['price'] for item in self.rules['shop'])
        for profile in self.scenarios['profiles']:
            path = self.path(profile)
            _, balances, _ = player_economy(path, self.rules, self.scenarios['horizons'], thresholds(self.rules))
            for week, balance in balances.items():
                gross = sum(row['sand'] for row in path[:week])
                self.assertEqual(balance['saved_sand'], gross)
                self.assertEqual(balance['after_shop'], gross - sum(prices[:balance['owned']]))
                self.assertGreaterEqual(balance['after_shop'], 0)
