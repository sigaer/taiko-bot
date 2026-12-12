"""Check the optimized path against independent per-mode and per-family scans."""
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot.intelligence_r19 import family_summary
from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RhythmProfile
from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration, correction
from test_intelligence_r19 import observations


class CalibrationReuseTests(unittest.TestCase):
    def test_every_mode_matches_independent_scans(self):
        for size in (0, 1, 9, 20, 155):
            rows = observations(size)
            for i, row in enumerate(rows):
                row['familyId'] = f'family:{i // 2}'
                row['normalizedResidual'] = (i % 11 - 5) / 100
                if i % 7 == 0:
                    row['features'] = {}
            cal = ResidualCalibration(rows)
            for mode, summary in cal.selection.items():
                errors = []
                cal.mode = mode
                for row in rows:
                    expected = correction(row, cal.fit, cal.scale, mode)
                    self.assertEqual(cal.bias(row), expected)
                    if row in cal.select and expected is not None:
                        errors.append(dict(row, absoluteError=abs(row['normalizedResidual'] - expected)))
                self.assertEqual(summary, family_summary(errors, 'absoluteError'))

    def test_one_selection_query_and_no_audit_refit(self):
        rows = observations(320)
        calls = []
        original = NeighborIndex.nearest_rows

        def record(index, target, limit):
            calls.append((index, target['canonicalChartId'], limit))
            return original(index, target, limit)

        with patch.object(NeighborIndex, 'nearest_rows', record):
            cal = ResidualCalibration(rows)
        selected = {row['canonicalChartId'] for row in cal.select}
        self.assertTrue(selected)
        self.assertEqual([(cid, limit) for idx, cid, limit in calls if idx is cal.fit_index and cid in selected],
                         [(row['canonicalChartId'], 48) for row in cal.select])
        rhythm = {r['canonicalChartId']: dict(eligibleForProfile=True, features={'ratio12': 1}, groups=[])
                  for r in rows}
        with patch.object(cal, 'bias', wraps=cal.bias) as bias:
            profile = RhythmProfile(cal, rhythm)
        self.assertEqual([call.args[0] for call in bias.call_args_list], cal.fit)
        self.assertEqual([r['adjustedResidual'] for r in profile.audit],
                         [r['adjustedResidual'] for r in cal.errors])

    def test_chart_lookup_keeps_all_occurrences_and_distinguishes_courses(self):
        rows = observations(200)
        first = ResidualCalibration(rows).audit[0]
        rows.extend([dict(first, normalizedResidual=.01),
                     dict(first, canonicalChartId='other-course', normalizedResidual=.05)])
        cal = ResidualCalibration(rows)
        for cid in (first['canonicalChartId'], 'other-course'):
            expected = [r['adjustedResidual'] for r in cal.errors if r['canonicalChartId'] == cid]
            self.assertEqual(cal.residuals_by_chart[cid], expected)
