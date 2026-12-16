"""Frozen, synthetic inputs for the ordinary R3 prediction stage."""
from datetime import datetime, timedelta, timezone
from random import Random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sakura_taiko_core.models.calculation import V2SongData
from sakura_taiko_core.recommendation import center, estimator as core
from taiko_bot.recommendation_pilot import pb_prediction_r173 as adapter
from taiko_bot.recommendation_pilot.prediction_r19 import GroupedCoreSession, GroupedV2Session


def fixture(n):
    now = datetime(2026, 12, 16, 5, tzinfo=timezone.utc)
    rng = Random(20261216)
    charts, features, best, data, rows = {}, {}, {}, {}, []
    for i in range(1, n + 1):
        course = 4 if i % 5 else 5
        key = i, course
        value = rng.uniform(6, 12)
        axes = [float(rng.randint(20, 70)) for _ in range(5)]
        charts[key] = dict(id=i, title=str(i), level=course, max_combo=1000,
                           initial_points=1000, ok_points=500, goku_score=1000000)
        features[key] = dict(const=value, stamina=axes[0], speed=axes[1], complex=axes[2],
                             rhythm=axes[3], hs_change=axes[4], big_song=50., accuracy_power=50.,
                             score=value, bpm='167')
        data[key] = V2SongData(i, course, str(i), 1000, value, value + .5, value + 1., *axes)
        miss, ok = rng.randint(0, 50), rng.randint(0, 180)
        pb = 1000000 - ok * 500 - miss * 1000
        best[key] = dict(song_no=i, level=course, high_score=pb, good_cnt=1000 - miss - ok,
                         ok_cnt=ok, ng_cnt=miss, max_combo_cnt=650)
        rows.append(dict(canonicalChartId=f'song:{i}:course:{course}', song_id=i, level=course,
                         title=str(i), star=9, currentPB=pb, familyId=f'song:{i}', viewerUrl='',
                         cohort={}, scoreCeiling=1000000))
    table = [(float(i), float(i)) for i in range(1, 17)]
    samples = core._build_history_samples(best, {}, features, {}, table, default_ids={},
                                          chart_by_key=charts, today=now.date())
    first = object.__new__(GroupedCoreSession)
    first.base = core.ScoreEstimatorProfile(None, None, None, best, {}, features, {}, table, samples, charts, {})
    first.family_ids, first.rating_rows, first.charts = {}, [], list(charts.values())
    second = GroupedV2Session(rows, dataset=SimpleNamespace(song_map=data, revision='synthetic'),
                              metadata=charts, ceilings={key: 1000000 for key in charts},
                              default_ids={}, input_revision='snapshot')
    scope = dict(profile='test', region='CN', catalogRevision='catalog',
                 scoreRevision='snapshot', portfolioRevision='pub')
    return rows, {'V1': first, 'V2': second}, scope, now - timedelta(days=1), now, features, {}, set()


class PredictionReuse(unittest.TestCase):
    def test_explanation_matches_old_core_and_does_not_rescan_samples(self):
        rows, sessions, scope, cutoff, now, *_ = fixture(100)
        session = sessions['V1']
        session.restrict({r['familyId'] for r in rows})
        for row in (rows[0], rows[4]):
            options = dict(scope=scope, feature_cutoff=cutoff, as_of=now)
            with patch.object(adapter, '_SUPPORTS_EVIDENCE', False):
                before = session.predict(row, **options)
            self.assertEqual(before['status'], 'available')
            self.assertNotIn(row['familyId'], before['neighborFamilies'])
            with patch.object(core, '_select_chart_evidence', wraps=core._select_chart_evidence) as select:
                self.assertEqual(session.predict(row, **options), before)
                self.assertEqual(select.call_count, 1)
            self.assertEqual(session.predict(row, explain=False, **options)['neighborEvidence'], [])

    def test_overflow_boundary_and_unrelated_dimensions(self):
        dims = center.TARGET_SCORE_MULTIDIM_DIMS
        profile = SimpleNamespace(user_dim_capacity=dict.fromkeys(dims, 100.))
        threshold = center.TARGET_SCORE_MULTIDIM_OVERFLOW_TRIGGER * 100.
        required = {dims[0]: threshold - .001, 'accuracy_power': 200.}
        self.assertEqual(center._dimension_overflow_slacks(profile, required), {})
        required[dims[0]] = threshold
        self.assertEqual(center._dimension_overflow_slacks(profile, required),
                         {dims[0]: center.TARGET_SCORE_SINGLE_DIM_OVERFLOW_SLACK})
        required[dims[1]] = threshold
        with patch.object(center, '_required_capacity_usage_ratio', wraps=center._required_capacity_usage_ratio) as ratio:
            self.assertEqual(center._dimension_overflow_slacks(profile, required),
                             dict.fromkeys(dims[:2], -center.TARGET_SCORE_MULTIDIM_OVERFLOW_PENALTY))
            self.assertEqual(ratio.call_count, len(dims))
        self.assertTrue(core._dims_within_capacity(profile, None, {}))

    def test_offline_adapters_query_the_same_overflow_policy(self):
        from taiko_bot.offline import score_estimator, target_recommend
        dims = center.TARGET_SCORE_MULTIDIM_DIMS
        profile = SimpleNamespace(user_dim_capacity=dict.fromkeys(dims, 100.))
        for required in ({}, {dims[0]: 120.}, dict.fromkeys(dims, 120.)):
            slacks = center._dimension_overflow_slacks(profile, required)
            for key in (*dims, 'accuracy_power'):
                for adapter_module in (score_estimator, target_recommend):
                    self.assertEqual(adapter_module._single_dim_overflow_slack(profile, required, key),
                                     slacks.get(key, 0.))

    def test_quantiles_preserve_missing_values_ties_and_default(self):
        pairs = core._weighted_pairs([None, 1., 2., 3., 2., float('nan')], [9, 0, 1, 2, 1, 4])
        self.assertEqual(core._quantile_from_pairs(pairs, .5, default=-1.), 2.)
        self.assertEqual(core._quantile_from_pairs(pairs, .51, default=-1.), 3.)
        self.assertEqual(core._quantile_from_pairs([], .5, default=-1.), -1.)
