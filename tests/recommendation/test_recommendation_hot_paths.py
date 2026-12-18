"""Synthetic equivalence checks for the two recommendation entry points."""
from random import Random
from types import SimpleNamespace
import unittest

from sakura_taiko_core.recommendation import estimator as core
from sakura_taiko_core.models.calculation import V2SongData
from sakura_taiko_core.rating.v2 import (_calc_full_score_refs_for_snapshot,
    _calculate_v2_from_chart, aggregate_topN_value_v2)
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
from taiko_bot.overall_rating_recommendation import recommend, target_performance, ACCURACY_STEPS


class HotPathTests(unittest.TestCase):
    def test_same_distance_order_precision_and_cutoffs(self):
        rng = Random(31)
        def vector():
            return tuple(rng.choice([.1, .2, .45, .7]) for _ in range(8))
        samples = [SimpleNamespace(vector=vector(), level=i % 2 + 4,
                                   accuracy_rate=i % 3, accuracy_power=i % 4) for i in range(180)]
        samples.extend([samples[3], samples[3]])
        for _ in range(24):
            v = vector()
            def distance(s):
                d = [a - b for a, b in zip(s.vector, v)]
                return (2.2*d[0]**2 + 1.4*d[1]**2 + 1.6*d[2]**2 + 1.2*d[3]**2
                        + 1.2*d[4]**2 + .8*d[5]**2 + .6*d[6]**2 + .5*d[7]**2)
            ranked = sorted(((s, distance(s)) for s in samples), key=lambda pair: pair[1])
            close = [(s, d) for s, d in ranked if d <= core.CHART_EVIDENCE_MAX_DISTANCE]
            exact = [(s, d) for s, d in close if s.level == 4][:core.SAME_LEVEL_NEIGHBORS]
            pooled = [(s, d) for s, d in close if s.level != 4]
            precision = [(s, d) for s, d in ranked if s.accuracy_rate and s.accuracy_power
                         and d <= core.PRECISION_EVIDENCE_MAX_DISTANCE]
            self.assertEqual(core._select_chart_evidence(samples, v, 4),
                ((exact + pooled)[:core.TOTAL_NEIGHBORS], precision[:core.PRECISION_EVIDENCE_LIMIT]))

    def test_full_recompute_across_twentieth_position(self):
        for profile in ('v2-center-20261010', 'v2-client-20261010'):
            songs = {(n, 4): V2SongData(n, 4, str(n), 1000, *([10.] * 8)) for n in range(1, 51)}
            refs = _calc_full_score_refs_for_snapshot('', tuple(songs.values()), profile=profile)
            records = [dict(song_no=n, level=4, good_cnt=1000-miss, ng_cnt=miss)
                       for n, miss in enumerate([20]*20 + list(range(25, 55)), 1)]
            prior = compute_all_v2_from_userdata_records(records, song_map=songs, profile=profile)
            def score(rows):
                return aggregate_topN_value_v2(rows, 'AI_rating', 20, full_score_refs=refs)
            actual = recommend(records, songs, set(songs), {}, profile, refs, 50)
            expected = {}
            for r in prior:
                others = [s for s in prior if s.song_id != r.song_id]
                for step in ACCURACY_STEPS:
                    goal = target_performance(r, 1000, step)
                    t = _calculate_v2_from_chart(songs[r.song_id, 4], accuracy_per=goal['target_accuracy'],
                                                 bad_per=goal['target_bad_rate'], profile=profile)
                    gain = score([*others, t]) - score(prior)
                    if gain > 1e-10:
                        expected[r.song_id] = (step, gain)
                        break
            self.assertEqual({r['song_id']: (r['accuracy_step'], r['rating_gain']) for r in actual.rows}, expected)
            self.assertEqual(expected[21][0], .01)
            self.assertNotIn(36, expected)
