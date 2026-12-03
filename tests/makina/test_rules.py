"""Independent examples from the R0.1 product specification (synthetic chart IDs)."""
import unittest
from itertools import permutations

from scripts.makina.rules import Task, evaluate_week, load_rules


class RuleExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def week(self, issued, completed=None, seen=None, *, invalidated=()):
        return evaluate_week(self.rules, issued, issued if completed is None else completed,
                             seen if seen is not None else {}, invalidated=invalidated)

    def test_complete_plan_and_incremental_rewards(self):
        tasks = [Task('replay', f'r{i}', 'play') for i in range(5)]
        tasks += [Task('discovery', f'd{i}', 'first') for i in range(3)]
        tasks += [Task('score_growth', f'f{i}', 'flag') for i in range(2)]
        tasks += [Task('score_growth', 'pb', 'pb')]
        tasks += [Task('specialist', f't{i}', 'challenge') for i in range(2)]
        tasks += [Task('crown', 'c1', 'milestone', 0, 3), Task('crown', 'c2', 'milestone', 2, 3)]
        tasks += [Task('commission', name, name, behavior_category='score_growth')
                  for name in ('daily', 'growth', 'stretch')]
        result = self.week(tasks)
        self.assertEqual((result['raw_cap'], result['raw_earned'], result['normalized_growth']), (100, 100, 100))
        self.assertEqual((result['exp'], result['sand'], result['bond']), (100, 80, 4))
        self.assertEqual(result['cycle_quality'], 'full')
        self.assertEqual([row['exp'] for row in self.rules['tiers']], [10, 15, 20, 25, 30])
        self.assertEqual([row['sand'] for row in self.rules['tiers']], [10, 10, 15, 20, 25])

    def test_limited_and_insufficient_awards(self):
        tasks = [Task('replay', 'r', 'play'), Task('discovery', 'd', 'first'), Task('specialist', 't', 'basic')]
        limited = self.week(tasks)
        self.assertEqual((limited['raw_cap'], limited['normalized_growth'], limited['cycle_quality']), (17, 80, 'limited'))
        self.assertEqual((limited['exp'], limited['sand'], limited['bond']), (70, 55, 2))
        short = self.week(tasks[:2])
        self.assertEqual((short['raw_cap'], short['exp'], short['sand'], short['bond']), (9, 0, 0, 1))
        self.assertEqual(short['cycle_quality'], 'insufficient')
        empty = self.week([])
        self.assertEqual((empty['raw_cap'], empty['normalized_growth'], empty['bond']), (0, 0, 0))

    def test_normalization_uses_floor_and_actual_frozen_rewards(self):
        tasks = [Task('replay', 'r', 'play'), Task('discovery', 'd', 'first'),
                 Task('score_growth', 's', 'pb'), Task('specialist', 't', 'progress')]
        result = self.week(tasks, tasks[:2])
        self.assertEqual((result['raw_cap'], result['raw_earned'], result['normalized_growth']), (23, 9, 39))
        self.assertEqual((result['exp'], result['sand'], result['bond']), (10, 10, 1))

    def test_repeat_and_unassigned_target(self):
        replay = Task('replay', 'r', 'play')
        invalid = Task('replay', 'outside-plan', 'play')
        result = self.week([replay], [replay] * 10 + [invalid])
        self.assertEqual((result['raw_earned'], result['raw_cap']), (2, 2))
        self.assertEqual(self.week([replay], [invalid])['raw_earned'], 0)

    def test_pb_and_flag_share_a_per_chart_ceiling(self):
        pb = Task('score_growth', 'c', 'pb')
        flag = Task('score_growth', 'c', 'flag')
        self.assertEqual(self.week([pb, flag], [pb])['points']['score_growth'], 3)
        for events in permutations([pb, flag, pb]):
            result = self.week([pb, flag], list(events))
            self.assertEqual((result['raw_cap'], result['raw_earned']), (6, 6))
        for kind, expected in [('pb', 9), ('flag', 12)]:
            tasks = [Task('score_growth', f'c{i}', kind) for i in range(6)]
            self.assertEqual(self.week(tasks)['raw_earned'], expected)

    def test_crown_transitions_and_permanent_overflow(self):
        for old, new, points in [(0, 1, 3), (1, 2, 5), (2, 3, 6), (0, 3, 14)]:
            task = Task('crown', 'one', 'milestone', old, new)
            seen = {}
            self.assertEqual(self.week([task], [task] * 10, seen)['points']['crown'], points)
            repeat = self.week([task], [task], seen)
            self.assertEqual((repeat['raw_earned'], repeat['raw_cap']), (0, 0))
        tasks = [Task('crown', c, 'milestone', 0, 3) for c in ('a', 'b', 'c')]
        seen = {}
        self.assertEqual(self.week(tasks, tasks, seen)['raw_earned'], 20)
        self.assertEqual(seen, {'a': 3, 'b': 3, 'c': 3})
        self.assertEqual(self.week(tasks, tasks, seen)['raw_earned'], 0)

    def test_account_scoped_crown_state(self):
        task = Task('crown', 'same-chart', 'milestone', 0, 2)
        first, second = {}, {}
        self.assertEqual(self.week([task], [task], first)['raw_earned'], 8)
        self.assertEqual(self.week([task], [task], second)['raw_earned'], 8)
        self.assertEqual(self.week([task], [task], first)['raw_earned'], 0)

    def test_level_curve_and_prices(self):
        rules = self.rules
        costs = [rules['exp_base'] + rules['exp_step'] * n for n in range(rules['level_cap'] - 1)]
        self.assertEqual((sum(costs[:9]), sum(costs)), (1260, 8410))
        self.assertEqual(rules['bond_thresholds'], [0, 5, 12, 22, 35, 51, 70, 92, 117, 145])
        self.assertEqual(rules['bond_by_behavior_count'], [0, 0, 1, 2, 3, 4])
        self.assertEqual([item['price'] for item in rules['shop']], [60, 80, 100, 120, 160, 180, 240])

    def test_overlapping_crown_evidence_and_unobserved_gap(self):
        def crown(old, new):
            return Task('crown', 'single-chart', 'milestone', old, new)

        self.assertEqual(self.week([crown(0, 1), crown(2, 3)])['raw_earned'], 9)
        self.assertEqual(self.week([crown(0, 1), crown(1, 2), crown(0, 3)])['raw_earned'], 14)
        self.assertEqual(self.week([crown(0, 2), crown(2, 1)])['raw_earned'], 0)

    def test_commission_does_not_create_a_duplicate_behavior_category(self):
        tasks = [
            Task('replay', 'r', 'play'),
            Task('discovery', 'd', 'first'),
            Task('score_growth', 's', 'pb'),
            Task('specialist', 't', 'basic'),
            Task('commission', 's', 'daily', behavior_category='score_growth'),
        ]
        result = self.week(tasks)
        self.assertEqual(result['active_behavior_categories'],
                         ['discovery', 'replay', 'score_growth', 'specialist'])
        self.assertEqual(result['variety_cap'], 6)
        self.assertEqual(result['variety_points'], 6)
        self.assertEqual(result['bond'], 3)

    def test_independent_commission_maps_to_its_source_behavior(self):
        tasks = [
            Task('replay', 'r', 'play'),
            Task('discovery', 'd', 'first'),
            Task('score_growth', 's', 'pb'),
            Task('crown', 'c', 'milestone', 0, 1),
            Task('commission', 't', 'daily', behavior_category='specialist'),
        ]
        result = self.week(tasks)
        self.assertEqual(len(result['active_behavior_categories']), 5)
        self.assertIn('specialist', result['completed_behavior_categories'])
        self.assertEqual(result['bond'], 4)

    def test_system_invalidation_adjusts_budget_but_preserves_issue_quality(self):
        tasks = [
            Task('replay', 'r', 'play'),
            Task('discovery', 'd', 'first'),
            Task('score_growth', 's', 'pb'),
            Task('specialist', 't', 'basic'),
        ]
        result = self.week(tasks, tasks[:3], invalidated=[tasks[3]])
        self.assertEqual(result['cycle_quality'], 'full')
        self.assertEqual(result['active_categories'], ['replay', 'discovery', 'score_growth', 'specialist'])
        self.assertEqual(result['valid_categories'], ['replay', 'discovery', 'score_growth'])
        self.assertEqual(result['active_behavior_categories'], ['discovery', 'replay', 'score_growth'])
        self.assertEqual((result['raw_cap'], result['raw_earned'], result['normalized_growth']), (14, 14, 100))
        self.assertEqual((result['exp'], result['sand'], result['bond']), (100, 80, 2))

    def test_player_abandonment_keeps_the_frozen_budget(self):
        tasks = [
            Task('replay', 'r', 'play'),
            Task('discovery', 'd', 'first'),
            Task('score_growth', 's', 'pb'),
            Task('specialist', 't', 'basic'),
        ]
        result = self.week(tasks, [])
        self.assertEqual(result['raw_cap'], 22)
        self.assertEqual(result['raw_earned'], 0)
        self.assertEqual(result['cycle_quality'], 'full')
        self.assertEqual((result['exp'], result['sand'], result['bond']), (0, 0, 0))

    def test_commission_requires_an_underlying_behavior(self):
        with self.assertRaises(ValueError):
            self.week([Task('commission', 'c', 'daily')])

    def test_score_quota_order_does_not_change_the_budget(self):
        tasks = [Task('score_growth', chart, kind)
                 for chart, kind in [('a', 'pb'), ('a', 'flag'), ('b', 'pb'), ('c', 'flag')]]
        for order in permutations(tasks):
            self.assertEqual(self.week(tasks, list(order))['raw_earned'], 15)
