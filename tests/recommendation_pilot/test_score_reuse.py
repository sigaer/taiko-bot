"""Compare observation-only predictions and vectorized search with full scalar prediction."""
import random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot.prediction_r19 import GroupedCoreSession, GroupedV2Session
from taiko_bot.recommendation_pilot.v2_prediction_r18 import V2PBSession
from taiko_bot.recommendation_pilot.pb_prediction_r173 import CorePBSession
from test_v2_prediction_r18 import fixture


class ScoreReuse(unittest.TestCase):
    def test_v2_exact_order_and_distances(self):
        rng = random.Random(1234)
        rows, options = fixture()
        session = GroupedV2Session(rows, **options)
        session.restrict(set())
        scales = [0, 0.5, 2, 1]
        pool = {i: dict(chart=str(i), vector=(i % 3, rng.random(), i % 4, 1)) for i in range(120)}
        for vector in [(0, .5, 1, 1), (1, .3, 3, 0), (0, .8, 2, 1), (2, 1, 1, 1),
                       (0, .3, 2**54, 1)]:
            self._compare(session, vector, pool, scales)
        tied = {i: dict(chart=str(i), vector=(0, 1, 2, 1)) for i in reversed(range(50))}
        self._compare(session, (0, .5, 1, 1), tied, scales)
        big = {i: dict(chart=str(i), vector=(0, 1, 2**54+i, 1)) for i in range(30)}
        self._compare(session, (0, 1, 2**54, 1), big, scales)

    def _compare(self, session, vector, pool, scales):
        target = dict(course=4, family='held', vector=vector)
        self.assertEqual(session._neighbors(target, pool, scales),
                         V2PBSession._neighbors(session, target, pool, scales))

    def test_count_belongs_to_one_ratings_list(self):
        session = object.__new__(GroupedCoreSession)
        session.restrict(set())
        rows = [SimpleNamespace(song_id=i, level=4) for i in [1, 1, 2]]
        with patch.object(session, 'identity', side_effect=lambda s, c: (s, c)) as identity:
            self.assertEqual(session._rating_count(rows), 2)
            self.assertEqual(session._rating_count(rows), 2)
            self.assertEqual(identity.call_count, 3)
            session.restrict({'song:1'})
            self.assertEqual(session._rating_count(rows[:1]), 1)

    def test_observations_keep_controls_without_second_neighbor_scan(self):
        from sakura_taiko_core.recommendation import estimator as core
        session = object.__new__(GroupedCoreSession)
        session.restrict(set())
        profile = SimpleNamespace(chart_by_key={(1, 4): {}}, title_keys_by_id={1:'name'},
                                  features_by_key={}, features_by_title_level={}, const_table={},
                                  samples=[], stable_profile=SimpleNamespace(), pb_profile=SimpleNamespace())
        row = dict(song_id=1, level=4)
        def base(*args, **kwargs):
            return dict(status='available', predictedPB=900000, provenance={}, evidence={'prediction':{}})
        with patch.object(CorePBSession, 'predict', side_effect=base), \
                patch.object(session, 'profile_for', return_value=(profile, [])), \
                patch.object(session, 'family', return_value='song:1'), \
                patch.object(core, 'resolve_chart_feature', return_value={}), \
                patch.object(core, 'required_dims_for_target_accuracy', return_value={'speed': 1}), \
                patch.object(core, '_chart_vector', return_value=()), \
                patch.object(core, '_select_chart_evidence', return_value=([], [])) as scan:
            observed = session.predict(row, explain=False)
            scan.assert_not_called()
            full = session.predict(row)
            scan.assert_called_once()
            for key in ('status', 'predictedPB', 'sixDimensionDemand'):
                self.assertEqual(observed[key], full[key])
