"""Verify complete, ordered evidence including ties and sparse calibration rows."""
from random import Random
from types import SimpleNamespace
import os
import unittest
from unittest.mock import patch

from sakura_taiko_core.recommendation import estimator as core
from taiko_bot.portfolio import score_capacity
from taiko_bot.recommendation_pilot.history_index import indexed
from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex


class GroupedPrediction(unittest.TestCase):
    def test_history_selection_matches_full_core_scan(self):
        rng = Random(475)
        for width in (0., 1.e-15, .2, 2.):
            def vector():
                return tuple(width * rng.random() for _ in range(8))

            samples = [SimpleNamespace(vector=vector(), level=rng.choice([4, 5]),
                                       identity=i // 3, const_value=12., accuracy_rate=i % 4, accuracy_power=i % 3)
                       for i in range(900)]
            history = indexed(samples)
            for identity in (0, 11, 999):
                target = vector()
                others = [s for s in samples if s.identity != identity]
                for level in (4, 5):
                    actual = history.evidence_pool(identity, target, level)
                    self.assertEqual(core._select_chart_evidence(others, target, level),
                                     core._select_chart_evidence(actual, target, level))
                self.assertEqual(core._select_precision_evidence(others, target),
                                 core._select_precision_evidence(history.evidence_pool(identity, target, None), target))

    def test_shared_statistics_are_local_to_one_fit(self):
        rows = [SimpleNamespace(vector=(0.,) * 8, level=i % 2 + 4, identity=i,
                                accuracy_rate=1., accuracy_power=1., weight=1.,
                                age_days=i, const_value=13. + i / 200, score_ratio=i / 200)
                for i in range(180)]
        short = rows[:100]
        self.assertIs(indexed(short), short)
        for subset in (rows, rows[:-36]):
            history = indexed(subset)
            self.assertEqual(history.max_const, max(r.const_value for r in subset))
            self.assertEqual(history.exact_pool(4), core._select_exact_pool(subset, 4))
            for constant in (13.6, 14., 15.5, 13.6):
                self.assertEqual(history.band_cap(constant), core._difficulty_band_cap(subset, constant))

    def test_batched_residuals_preserve_distances_and_family_order(self):
        rng = Random(91)
        for size in (3, 12, 37):
            scale = {str(i): .3 + rng.random() for i in range(size)}
            rows = [dict(familyId=i % 73, canonicalChartId=str(i % 95),
                         features={k: rng.choice([None, 0, 2, rng.random()]) for k in scale})
                    for i in range(315)]
            rows.extend(dict(r, familyId=-1) for r in rows[:50])
            original, batched = NeighborIndex(rows, scale), NeighborIndex(rows, scale)
            for limit in (5, 12, 24, 48):
                batched.prime(rows, limit)
                self.assertTrue(batched.pending)
                for r in rows:
                    def result(index):
                        return [(d.hex(), id(item)) for d, item in index.nearest_rows(r, limit)]
                    self.assertEqual(result(original), result(batched))

    def test_extra_workers_respect_explicit_limits(self):
        for cores, setting, expected in [(8, '', 6), (4, '', 2), (8, '4', 4), (8, '1', 1)]:
            with patch.dict(os.environ, {score_capacity.SETTING: setting}), \
                    patch.object(score_capacity, 'cpu_capacity', return_value=cores):
                self.assertEqual(score_capacity.worker_count(large_batch=True), expected)
