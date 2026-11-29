from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from taiko_bot.recommendation_pilot.personal_prediction_r16 import generate_context
from taiko_bot.recommendation_pilot.target_context_r16 import assess_target


def fixture():
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    row = dict(song_id=1, level=4, score=900000, target_score=1000000)
    scope = dict(profile='synthetic', region='CN', canonicalChartId='song:1:course:4',
        catalogRevision='catalog', sourceHash='actual-source-hash', scoreRevision='scores',
        portfolioRevision='portfolio', availability='active')
    defaults = {1: 1, 101: 1}
    samples = [SimpleNamespace(identity=_get_recommend_identity_key(i, 4, default_ids=defaults),
        level=4, age_days=1) for i in range(2, 27)]
    profile = SimpleNamespace(default_ids=defaults, samples=samples, rating_path='existing-rating-path')
    estimator = SimpleNamespace(build_score_estimator_profile=Mock(return_value=profile))
    calculator = SimpleNamespace(compute_all_from_userdata_records=Mock(return_value=[{} for _ in range(25)]))
    estimate = SimpleNamespace(stable=SimpleNamespace(score=960000, neighbor_count=9),
        pb=SimpleNamespace(score=975000, neighbor_count=9), current_score=900000,
        score_ceiling_35ips=1100000, reliability=82.35, data_sufficiency='ok')
    records = [dict(song_no=1, level=4), dict(song_no=101, level=4), dict(song_no=2, level=4)]
    return row, records, calculator, estimator, scope, now, estimate


class PersonalPredictionTests(unittest.TestCase):
    def run_context(self, inputs, cutoff='default'):
        row, records, calculator, estimator, scope, now, estimate = inputs
        with patch('taiko_bot.recommendation_pilot.personal_prediction_r16._estimate_with_profile',
                   return_value=estimate) as calculate:
            out = generate_context(row, records, calculator=calculator, estimator=estimator,
                scope=scope, feature_cutoff=now-timedelta(days=1) if cutoff == 'default' else cutoff,
                as_of=now)
        return out, calculate

    def test_actual_counts_units_and_independent_profile_enable_calibration(self):
        values = fixture(); row, records, calculator, estimator, scope, now, estimate = values
        original = deepcopy((row, records, scope))
        out, calculate = self.run_context(values)
        estimator.build_score_estimator_profile.assert_called_once_with(records, exclude_song_id=1, exclude_level=4)
        passed_records = calculator.compute_all_from_userdata_records.call_args.args[0]
        self.assertEqual(passed_records, [dict(song_no=2, level=4)])
        self.assertEqual(out['evidence']['prediction']['stableNeighborCount'], 9)
        self.assertAlmostEqual(out['evidence']['estimate']['reliability'], .8235)
        self.assertEqual(out['evidence']['rating']['sampleCount'], 25)
        self.assertTrue(out['evidence']['prediction']['targetIdentityExcluded'])
        self.assertEqual(calculate.call_args.kwargs['today'], now.date())
        context = assess_target(row, None, out, as_of=now)
        self.assertEqual(context['calibration']['suggestedTargetScore'], 960000)
        self.assertEqual(context['personalAssessment'], 'too_high')
        self.assertEqual((row, records, scope), original)

    def test_missing_stale_cutoff_and_hash_do_not_get_manufactured(self):
        for cutoff in (None, fixture()[5]-timedelta(days=31)):
            values = fixture(); out, _ = self.run_context(values, cutoff)
            result = assess_target(values[0], None, out, as_of=values[5])
            self.assertIsNone(result['calibration'])
            self.assertEqual(out['evidence']['prediction']['featureCutoff'],
                             cutoff.isoformat() if cutoff else None)
        values = fixture(); values[4].pop('sourceHash')
        out, _ = self.run_context(values)
        self.assertIsNone(out['action']['sourceHash'])
        self.assertIsNone(assess_target(values[0], None, out, as_of=values[5])['calibration'])

    def test_alias_in_samples_fails_independence(self):
        values = fixture(); profile = values[3].build_score_estimator_profile.return_value
        profile.samples.append(SimpleNamespace(identity=_get_recommend_identity_key(101, 4,
            default_ids=profile.default_ids), level=4, age_days=1))
        out, _ = self.run_context(values)
        self.assertFalse(out['evidence']['prediction']['targetIdentityExcluded'])
        self.assertIsNone(assess_target(values[0], None, out, as_of=values[5])['calibration'])

    def test_real_low_reliability_missing_neighbors_and_hard_mismatch_are_rejected(self):
        for change in ('reliability', 'neighbors', 'mismatch'):
            values = fixture(); estimate = values[-1]
            if change == 'reliability': estimate.reliability = 59.99
            elif change == 'neighbors': estimate.stable.neighbor_count = 0
            else:
                estimate.data_sufficiency = 'hard_mismatch'; estimate.stable = None; estimate.pb = None
            out, _ = self.run_context(values)
            self.assertIsNone(assess_target(values[0], None, out, as_of=values[5])['calibration'])

    def test_crown_and_unplayed_inputs_do_not_run_prediction(self):
        for change in (dict(target_key='full_combo'), dict(is_unplayed=True), dict(target_score=None)):
            values = fixture(); values[0].update(change)
            with self.assertRaises(ValueError): self.run_context(values)
            values[3].build_score_estimator_profile.assert_not_called()
