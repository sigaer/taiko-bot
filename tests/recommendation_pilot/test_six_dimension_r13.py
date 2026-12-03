"""Synthetic profile-relative match tests; unchanged Core provides semantics."""
from copy import deepcopy
from dataclasses import replace
import unittest

from fixtures import catalog, records
from sakura_taiko_core.recommendation.candidates import build_all_stats_from_records
from taiko_bot.recommendation_pilot.six_dimension import (
    ATTRIBUTES, DIMENSIONS, Reference, build_reference, chart_feature, match,
)
from taiko_bot.recommendation_pilot.six_dimension_r13 import match_candidate, rank_pool


class SixDimensionR13Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats, cls.songs, cls.table = build_all_stats_from_records(records(), catalog(), default_ids={})
        stat = cls.stats[0]
        cls.reference = Reference(tuple(getattr(stat, dim) for dim in ATTRIBUTES), stat.accuracy, 20, 'rating')
        cls.feature = chart_feature(cls.songs['1'])

    def fit(self, reference=None, feature=None, target='stamina'):
        return match_candidate(reference or self.reference, feature or self.feature,
                               self.table, target_dimension=target)

    def test_same_accuracy_same_chart_uses_same_core_units(self):
        result = self.fit()
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['band'], 'matched')
        for dim in DIMENSIONS:
            self.assertAlmostEqual(result['ratios'][dim], 1)
            self.assertAlmostEqual(result['demand'][dim], result['capacity'][dim])
            self.assertEqual(result['axes'][dim]['direction'], 'higher-demand-capacity-ratio-is-harder')

    def test_skewed_off_axis_capacity_is_separate_from_target_load(self):
        capacity = list(self.reference.capacity)
        capacity[DIMENSIONS.index('speed')] *= .5
        result = self.fit(replace(self.reference, capacity=tuple(capacity)))
        self.assertAlmostEqual(result['targetAxis']['ratio'], 1)
        self.assertEqual(result['targetAxis']['band'], 'matched')
        self.assertEqual(result['offAxis']['band'], 'over-demand')
        self.assertEqual(result['offAxis']['bottleneckDimensions'], ['speed'])
        self.assertEqual(result['band'], 'over-demand')
        self.assertFalse(result['provesTrainingValue'])
        self.assertFalse(result['provesReadiness'])

    def test_target_axis_is_explicit_and_independent_of_reference_basis(self):
        capacity = list(self.reference.capacity)
        capacity[DIMENSIONS.index('stamina')] *= 2
        ref = replace(self.reference, capacity=tuple(capacity), basis='speed')
        stamina, speed = self.fit(ref), self.fit(ref, target='speed')
        self.assertEqual(stamina['targetAxis']['band'], 'lighter')
        self.assertEqual(speed['targetAxis']['band'], 'matched')
        self.assertEqual(stamina['referenceBasis'], 'speed')

    def test_same_chart_has_profile_relative_demand_for_different_capacities(self):
        low = self.fit(replace(self.reference, capacity=tuple(value * .8 for value in self.reference.capacity)))
        high = self.fit(replace(self.reference, capacity=tuple(value * 1.5 for value in self.reference.capacity)))
        self.assertEqual(low['band'], 'over-demand')
        self.assertEqual(high['band'], 'lighter')
        self.assertEqual(low['demand'], high['demand'])
        self.assertNotIn('rating', low)

    def test_bounded_gap_is_explicit_experimental_band(self):
        ref = replace(self.reference, capacity=tuple(value / 1.1 for value in self.reference.capacity))
        result = self.fit(ref)
        self.assertEqual(result['band'], 'bounded-gap')
        self.assertIn('experimental', result['thresholdsVersion'])
        self.assertEqual(self.fit(target='daigouryoku')['targetDimension'], 'big_song')

    def test_all_axes_follow_core_direction_without_raw_scale_subtraction(self):
        original = self.fit()
        for index, dimension in enumerate(DIMENSIONS):
            capacity = list(self.reference.capacity)
            capacity[index] *= .5
            result = self.fit(replace(self.reference, capacity=tuple(capacity)))
            self.assertAlmostEqual(result['ratios'][dimension], original['ratios'][dimension] * 2)
        for dimension in ('stamina', 'speed', 'rhythm', 'complex'):
            result = self.fit(feature=dict(self.feature, **{dimension: self.feature[dimension] * 2}))
            self.assertGreater(result['ratios'][dimension], original['ratios'][dimension])

    def test_missing_zero_nonfinite_and_malformed_inputs_are_unknown(self):
        for value in (0, -1, None, float('nan'), float('inf'), True, '1'):
            with self.subTest(value=value):
                feature = dict(self.feature, speed=value)
                self.assertEqual(self.fit(feature=feature)['status'], 'unknown')
        for ref in (None, replace(self.reference, capacity=None),
                    replace(self.reference, capacity=(0,) * 6), replace(self.reference, chart_count=9)):
            self.assertEqual(match_candidate(ref, self.feature, self.table, target_dimension='stamina')['status'], 'unknown')
        for table in (None, [], [(8, 10), (8, 11)], [('8', 10)], [None]):
            self.assertEqual(match_candidate(self.reference, self.feature, table, target_dimension='stamina')['status'], 'unknown')
        self.assertEqual(self.fit(target='BPM')['status'], 'unknown')

    def test_bpm_and_unrelated_raw_features_do_not_imply_technique(self):
        original = self.fit()
        changed = self.fit(feature=dict(self.feature, BPM=999, rawPattern='invented', **{'双跳': True}))
        self.assertEqual(changed, original)
        self.assertNotIn('technicalType', changed)
        self.assertFalse(changed['provesTrainingValue'])

    def test_existing_reference_selection_and_matching_unchanged(self):
        before = deepcopy(self.stats)
        ref = build_reference(self.stats, basis='stamina')
        old_match = match(ref, self.feature, self.table)
        result = self.fit(ref)
        self.assertEqual(self.stats, before)
        self.assertEqual(match(ref, self.feature, self.table), old_match)
        self.assertEqual(result['ratios'], old_match['ratios'])
        self.assertEqual(result['referenceCharts'], ref.chart_count)
        self.assertIsNone(build_reference(self.stats[:1] * 20))

    def test_ordered_ranking_is_stable_and_does_not_mutate_m0(self):
        rows = [{'song_id': index, 'level': 4, 'target_score': 900000} for index in range(1, 5)]
        before = deepcopy(rows)
        matched = self.fit()
        weak = replace(self.reference, capacity=tuple(value * .5 for value in self.reference.capacity))
        matches = {'song:1:course:4': self.fit(weak), 'song:2:course:4': matched,
                   'song:3:course:4': deepcopy(matched)}
        ranked = rank_pool(rows, matches)
        self.assertEqual([row['song_id'] for row in ranked], [2, 3, 1, 4])
        self.assertEqual(rank_pool(rows, matches), ranked)
        self.assertEqual(rows, before)
        ranked[0]['target_score'] = 1
        self.assertEqual(rows, before)

    def test_pool_is_bounded_and_identity_conflict_gets_no_match(self):
        rows = [{'song_id': index, 'level': 4} for index in range(1, 101)]
        self.assertEqual(len(rank_pool(rows, {}, limit=100)), 60)
        self.assertEqual(rank_pool(rows, {}, limit=0), [])
        contradictory = {'song_id': 1, 'level': 4, 'canonicalChartId': 'song:2:course:4'}
        result = rank_pool([contradictory, rows[1]], {'song:2:course:4': self.fit()})
        self.assertEqual(result[0], rows[1])
        with self.assertRaises(ValueError):
            rank_pool(rows, {}, limit=-1)


if __name__ == '__main__':
    unittest.main()
