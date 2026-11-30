from types import SimpleNamespace
from unittest.mock import patch
import unittest

from scripts.recommendation_pilot.population_r172 import player_observation, coverage_summary, anonymous_aggregate
from sakura_taiko_core.rating.v1 import aggregate_topN_value


class PopulationTests(unittest.TestCase):
    def test_reusable_artifact_removes_owner_score_positions_recursively(self):
        value = dict(overall=dict(q50=100, currentPosition=dict(score=99)),
            sensitivity=dict(distribution=dict(q25=90, targetPosition=dict(score=101))))
        self.assertEqual(anonymous_aggregate(value),
            dict(overall=dict(q50=100), sensitivity=dict(distribution=dict(q25=90))))
        self.assertIn('currentPosition', value['overall'])

    def test_official_primary_and_remove_chart_rating_use_same_core(self):
        results = [SimpleNamespace(song_id=i, level=4, AI_rating=15-i*.1) for i in range(1,25)]
        payload = dict(songs=[dict(song_no=i, level=4, high_score=900000, full_combo_cnt=1)
                              for i in range(1,25)])
        with patch('sakura_taiko_core.score.calculation._compute_results_from_userdata_records', return_value=results) as compute:
            player, diag = player_observation('synthetic-account', payload,
                calculator=None, config={}, const_table=[], default_ids={}, duplicate_groups=[])
        self.assertEqual(player['rating'], aggregate_topN_value(results, 'AI_rating', 20))
        self.assertEqual(player['ratingExcludingChart']['song:1:course:4'],
                         aggregate_topN_value(results[1:], 'AI_rating', 20))
        self.assertNotIn('song:24:course:4', player['ratingExcludingChart'])
        self.assertEqual(player['ratingExcludingChartDefault'], player['rating'])
        self.assertTrue(player['charts'][0]['fullCombo'])
        self.assertIsNone(player['charts'][0]['dondafulCombo'])
        self.assertFalse(compute.call_args.kwargs['collapse_duplicate_versions'])

    def test_conflicting_identity_is_not_maximized_or_repeated_in_rating(self):
        payload = dict(songs=[dict(song_no=1, level=4, high_score=800000),
                              dict(song_no=1, level=4, high_score=900000)])
        with patch('sakura_taiko_core.score.calculation._compute_results_from_userdata_records', return_value=[]) as compute:
            player, diag = player_observation('synthetic-account', payload,
                calculator=None, config={}, const_table=[], default_ids={}, duplicate_groups=[])
        self.assertEqual(compute.call_args.args[0], [])
        self.assertEqual(player['charts'], [])
        self.assertIsNone(player['rating'])
        self.assertEqual(len(diag['ambiguousCharts']), 1)

    def test_coverage_is_anonymous_histogram(self):
        report = coverage_summary([0, 1, 20, 300, 600])
        self.assertEqual(report['median'], 20)
        self.assertEqual(sum(report['histogram'].values()), 5)
        self.assertEqual(coverage_summary([])['count'], 0)
