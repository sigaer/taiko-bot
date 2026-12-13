"""Synthetic frozen snapshots. Full V2 profiles, same-course personal neighbors."""
from dataclasses import replace
import json
import unittest

from sakura_taiko_core.models.calculation import V2SongData
from sakura_taiko_core.rating import v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
from taiko_bot.recommendation_v3.personal import Personal, style_for

PROFILE = 'v2-center-20261010'
CHART = V2SongData(1, 4, 'test', 1000, 8, 8, 8, 8, 8, 8, 8, 8)
LINE = dict(initial_points=1000, max_combo=1000, goku_score=1000000)
COHORT = dict(p50=990000, n=100, coverage=.8)


def record(i, score=900000, stages=1):
    good = score // 1000
    return dict(song_no=i, level=4, good_cnt=good, ng_cnt=1000-good,
                ok_cnt=0, high_score=score, stage_cnt=stages)


class PersonalTests(unittest.TestCase):
    def setUp(self):
        self.songs = {(i, 4): replace(CHART, song_id=i) for i in range(1, 25)}
        self.songs[1, 5] = replace(CHART, level=5)
        self.lines = {key: LINE for key in self.songs}
        self.refs = v2._calc_full_score_refs_for_snapshot('', tuple(self.songs.values()))
        self.records = [record(i) for i in range(1, 24)]
        self.records[0] = record(1, 850000, 4)

    def model(self, history=(), defaults=None, weak=False):
        stats = compute_all_v2_from_userdata_records(
            self.records, song_map=self.songs, default_ids=defaults, profile=PROFILE)
        if weak:
            stats = [replace(row, stamina_rt=row.stamina_rt * .7) for row in stats]
        return Personal(stats, self.songs, defaults or {}, PROFILE, self.refs, history, lines=self.lines)

    def test_axis_ablation_and_style(self):
        model = self.model()
        normal = model.predict((24, 4), LINE, None)
        weak = self.model(weak=True).predict((24, 4), LINE, None)
        self.assertEqual(set(normal['demand']), set(v2.V2_DIM_COLUMNS))
        self.assertEqual(normal['similarMedian'], weak['similarMedian'])
        self.assertLess(weak['predictedScore'], normal['predictedScore'])
        self.assertLess(weak['gaps']['体力'], normal['gaps']['体力'])
        self.assertNotIn('probability', normal)
        json.dumps(normal, allow_nan=False)
        axes = {d: self.refs[d].fullA * .5 for d in v2.V2_DIM_COLUMNS}
        self.assertEqual(style_for(axes, self.refs, 20), '均衡')
        axes['手速'] *= 1.2
        self.assertEqual(style_for(axes, self.refs, 20), '手速')
        self.assertEqual(style_for(axes, self.refs, 19), '均衡')

    def test_history_precedes_peers_and_repeated_publications(self):
        history = [[record(1, 840000, n)] for n in (1, 1, 2, 3)]
        model = self.model(history)
        observed = model.predict((1, 4), LINE, self.records[0])
        updated = model.predict((1, 4), LINE, self.records[0], COHORT)
        self.assertEqual(observed, updated)
        self.assertEqual(observed['recentChanges'], [0, 0, 10000])
        self.assertEqual(observed['similarCount'], 22)
        self.assertEqual(observed['similarMedian'], 900000)
        self.assertGreaterEqual(observed['predictedScore'], 850000)
        self.assertLess(observed['predictedScore'], 870000)
        self.assertIsNone(model.predict((1, 4), LINE, None))

    def test_cold_start_requires_personal_support(self):
        model = self.model()
        cold = model.predict((24, 4), LINE, None)
        nudged = model.predict((24, 4), LINE, None, COHORT)
        self.assertTrue(cold['firstChallenge'])
        self.assertEqual(cold['confidence'], 'low')
        self.assertGreater(nudged['predictedScore'], cold['predictedScore'])
        self.assertLessEqual(nudged['predictedScore'] - cold['predictedScore'], 5000)
        self.assertGreaterEqual(cold['uncertainty'], 25000)
        self.assertIsNone(model.predict((1, 5), LINE, None, COHORT))
        self.records = self.records[:19]
        self.assertIsNone(self.model().predict((24, 4), LINE, None, COHORT))

    def test_conflicts_and_aliases(self):
        model = self.model([[record(1, 860000)]])
        self.assertIsNone(model.predict((1, 4), LINE, self.records[0]))
        self.assertIsNone(model.predict((24, 4), dict(LINE, id=9), None))
        self.assertIsNone(model.predict((24, 4), dict(LINE, max_combo=999), None))
        model = self.model(defaults={1: 1, 24: 1})
        aliased = model.predict((24, 4), LINE, self.records[0])
        self.assertEqual(aliased['similarCount'], 22)
        self.assertEqual(aliased['similarMedian'], 900000)
