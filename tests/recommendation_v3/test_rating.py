"""Counterfactuals against independent, full V2 record replays."""
from copy import deepcopy
from dataclasses import replace
import unittest

from sakura_taiko_core.models.calculation import FullScoreRef, V2SongData
from sakura_taiko_core.rating.v2 import aggregate_topN_value_v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
from taiko_bot.recommendation_v3.rating import Rating, scenario


PROFILE = 'v2-center-20261010'
CHART = V2SongData(1, 4, 'Fixture', 1000, 8, 8, 8, 8, 8, 8, 8, 8)
LINE = dict(initial_points=1010, max_combo=1000, roll_total_seconds=1.5, balloon_hits=5)


class ScenarioTests(unittest.TestCase):
    def test_physical_lattice_and_personal_roll(self):
        prior = dict(good_cnt=820, ok_cnt=160, ng_cnt=20, high_score=911200, pound_cnt=30)
        for threshold in (920000, 950000, 999999, 1013000):
            goal = scenario(CHART, LINE, threshold, prior)
            self.assertEqual(goal['roll'], 30)
            self.assertEqual(goal['rollSource'], 'personal-pb')
            self.assertLessEqual(goal['miss'], 20)
            self.assertEqual(goal['good'] + goal['ok'] + goal['miss'], 1000)
            self.assertEqual((goal['good'] + goal['ok'] / 2) / 1000, goal['accuracy'])
            self.assertEqual(goal['score'], goal['good'] * 1010 + goal['ok'] * 500 + 3000)
            self.assertLessEqual(threshold, goal['score'])
            self.assertLess(goal['score'] - threshold, 510)
        self.assertIsNone(scenario(CHART, LINE, 1013001, prior))

    def test_roll_assumptions_and_rejections(self):
        goal = scenario(CHART, LINE, 900000, None)
        self.assertEqual(goal['roll'], 35)
        self.assertEqual(goal['miss'], 0)
        self.assertNotEqual(goal['accuracy'], goal['score'] / 1000000)
        no_roll = dict(max_combo=1000, initial_points=1010)
        conflict = dict(good_cnt=1000, ok_cnt=0, ng_cnt=0, high_score=990000, pound_cnt=8)
        self.assertEqual(scenario(CHART, no_roll, 980000, conflict)['roll'], 0)
        self.assertIsNone(scenario(CHART, LINE, 650000, None))
        for line in (None, {}, dict(LINE, max_combo=999), dict(LINE, initial_points=0),
                     dict(LINE, level=5), dict(LINE, id=2), dict(LINE, ok_points=505),
                     dict(LINE, roll_total_seconds=float('inf')), dict(LINE, balloon_hits=-1)):
            self.assertIsNone(scenario(CHART, line, 900000, None))


class RatingTests(unittest.TestCase):
    def setUp(self):
        self.songs = {(i, 4): replace(CHART, song_id=i) for i in range(1, 28)}
        self.songs[1, 5] = replace(CHART, level=5)
        self.records = [dict(song_no=i, level=4, good_cnt=980 - i, ng_cnt=20 + i)
                        for i in range(1, 24)]
        self.records.append(dict(song_no=27, level=4, good_cnt=985, ng_cnt=15))
        self.defaults = {1: 1, 27: 1}

    def replay(self, changes, refs):
        records = self.records[:]
        for (sid, level), goal in changes:
            records = [r for r in records if r['level'] != level or
                       self.defaults.get(r['song_no'], r['song_no']) != self.defaults.get(sid, sid)]
            records.append(dict(song_no=sid, level=level, good_cnt=goal['good'],
                                ok_cnt=goal['ok'], ng_cnt=goal['miss'], high_score=goal['score']))
        results = compute_all_v2_from_userdata_records(
            records, song_map=self.songs, default_ids=self.defaults, profile=PROFILE)
        return aggregate_topN_value_v2(results, 'AI_rating', 20, full_score_refs=refs)

    def test_replacements_entries_and_interactions(self):
        frozen = deepcopy(self.records)
        for threshold in (14, 0):  # regular and full-score-normalized branches
            refs = {'AI_rating': FullScoreRef(threshold, 16, 16)}
            engine = Rating(self.records, self.songs, self.defaults, PROFILE, refs)
            self.assertEqual(len(engine.results), 23)
            self.assertIn((1, 4), engine.top)
            self.assertNotIn((27, 4), engine.top)
            self.assertEqual(engine.baseline, self.replay([], refs))
            previous = []
            total = 0
            solo = 0
            for key in ((1, 4), (21, 4), (1, 5), (25, 4)):
                goal = scenario(self.songs[key], LINE, 1010000, None)
                solo += engine.simulate(key, goal)['gain']
                change = engine.simulate(key, goal, previous)
                self.assertEqual(change['currentRating'], self.replay(previous, refs))
                previous.append((key, goal))
                self.assertEqual(change['targetRating'], self.replay(previous, refs))
                self.assertGreater(change['gain'], 0)
                total += change['gain']
                self.assertIsNotNone(change['rankAfter'])
                if key == (1, 4):
                    self.assertEqual(change['rankBefore'], 1)
                    self.assertIsNone(change['replaced'])
                else:
                    self.assertIsNone(change['rankBefore'])
                    self.assertEqual(change['replaced'], (22 - len(previous), 4))
            self.assertNotAlmostEqual(total, solo)
            self.assertAlmostEqual(total, self.replay(previous, refs) - engine.baseline)
            self.assertEqual(engine.simulate((21, 4), goal)['currentRating'], engine.baseline)
        self.assertEqual(self.records, frozen)

    def test_demotion_promotes_previous_21st_and_sparse_entry(self):
        refs = {'AI_rating': FullScoreRef(14, 16, 16)}
        low = scenario(CHART, LINE, 820000, None)
        for size in (24, 2, 0):
            self.records = self.records[:size]
            engine = Rating(self.records, self.songs, self.defaults, PROFILE, refs)
            result = engine.simulate((1, 4), low)
            self.assertEqual(result['targetRating'], self.replay([((1, 4), low)], refs))
            if size == 24:
                self.assertIsNone(result['rankAfter'])
                outside = engine.simulate((23, 4), low)
                self.assertEqual(outside['gain'], 0)
                self.assertIsNone(outside['rankAfter'])
                self.assertEqual(outside['targetRating'], self.replay([((23, 4), low)], refs))
            with self.assertRaises(ValueError):
                engine.simulate((2, 4), low, [((1, 4), low), ((27, 4), low)])
