"""Independent checks of old-chart scenarios against a full Core recomputation."""
from copy import deepcopy
from dataclasses import replace
from math import ceil
import unittest

from sakura_taiko_core.models.calculation import FullScoreRef, V2SongData
from sakura_taiko_core.rating.v2 import _calculate_v2_from_chart, aggregate_topN_value_v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
from taiko_bot.dimension_recommendation import EmptyReason
from taiko_bot.overall_rating_recommendation import recommend, target_performance

PROFILE = 'v2-center-20261010'
REFS = {'AI_rating': FullScoreRef(14, 16, 16)}


def chart(song_id, level=4, notes=1000):
    return V2SongData(song_id, level, f'Song {song_id}', notes, 8, 8, 8, 8, 8, 8, 8, 8)


def record(song_id, accuracy=.97, level=4):
    good = round(accuracy * 1000)
    return dict(song_no=song_id, level=level, good_cnt=good, ng_cnt=1000 - good)


class OverallRatingTests(unittest.TestCase):
    def setUp(self):
        self.songs = {(i, 4): chart(i) for i in range(1, 27)}
        self.records = [record(i) for i in range(1, 21)]
        self.records += [record(21, .966), record(22, .961), record(23, .956), record(24, .95)]
        self.available = set(self.songs)

    def run_rec(self, **kwargs):
        return recommend(kwargs.pop('records', self.records), self.songs,
                         kwargs.pop('available', self.available), kwargs.pop('defaults', {}),
                         kwargs.pop('profile', PROFILE), kwargs.pop('refs', REFS),
                         kwargs.pop('limit', 50), **kwargs)

    def test_each_scenario_matches_full_replacement_and_keeps_existing_top20(self):
        before = deepcopy((self.records, self.songs, self.available))
        result = self.run_rec()
        base = compute_all_v2_from_userdata_records(self.records, song_map=self.songs, profile=PROFILE)
        aggregate = lambda rows: aggregate_topN_value_v2(rows, 'AI_rating', 20, full_score_refs=REFS)
        self.assertEqual(result.current_rating, aggregate(base))
        self.assertTrue(set(range(1, 21)).issubset(r['song_id'] for r in result.rows))
        for row in result.rows:
            target = _calculate_v2_from_chart(self.songs[row['song_id'], row['level']],
                accuracy_per=row['target_accuracy'], bad_per=row['target_bad_rate'], profile=PROFILE)
            replaced = [r for r in base if (r.song_id, r.level) != (row['song_id'], row['level'])] + [target]
            expected = aggregate(replaced)
            self.assertEqual(row['target_rating'], expected)
            self.assertAlmostEqual(row['rating_gain'], expected - result.current_rating)
            self.assertGreater(row['rating_gain'], 0)
        self.assertEqual(before, (self.records, self.songs, self.available))

    def test_smallest_positive_tier_first_then_gain_never_quotas(self):
        result = self.run_rec()
        by_id = {row['song_id']: row for row in result.rows}
        self.assertEqual([by_id[i]['accuracy_step'] for i in (21, 22, 23)], [.005, .01, .02])
        self.assertNotIn(24, by_id)  # Even +2pp only ties the existing Top20 floor.
        self.assertNotIn(25, by_id)  # Unplayed charts are not guessed.
        self.assertLess(result.rows.index(by_id[21]), result.rows.index(by_id[23]))
        self.assertLess(by_id[21]['rating_gain'], by_id[23]['rating_gain'])
        self.assertEqual(result.rows, sorted(result.rows,
            key=lambda r: (r['tier'], -r['rating_gain'], r['song_id'], r['level'])))
        self.assertEqual(self.run_rec(limit=4).rows, result.rows[:4])

    def test_round_up_to_achievable_judgments_and_cap_at_full_accuracy(self):
        current = _calculate_v2_from_chart(chart(1, notes=103), accuracy_per=99 / 103,
                                          bad_per=4 / 103, profile=PROFILE)
        goal = target_performance(current, 103, .005)
        expected_units = ceil((99 / 103 + .005) * 206)
        self.assertEqual(goal['target_accuracy'], expected_units / 206)
        self.assertEqual(goal['target_good'] + goal['target_ok'] + goal['target_miss'], 103)
        self.assertEqual((goal['target_good'] + goal['target_ok'] / 2) / 103, goal['target_accuracy'])
        self.assertEqual(goal['target_miss'] / 103, goal['target_bad_rate'])
        full = target_performance(replace(current, accuracy=.999), 103, .005)
        self.assertEqual((full['target_accuracy'], full['target_good'], full['target_ok'], full['target_miss']),
                         (1, 103, 0, 0))

    def test_duplicate_versions_replace_one_family_and_prefer_playable_default(self):
        self.songs[101, 4] = chart(101)
        defaults = {1: 1, 101: 1}
        records = self.records + [record(101, .98)]
        result = self.run_rec(records=records, defaults=defaults)
        row = next(r for r in result.rows if r['song_id'] == 1)
        self.assertNotIn(101, [r['song_id'] for r in result.rows])
        self.assertEqual(row['accuracy'], .98)
        base = compute_all_v2_from_userdata_records(records, song_map=self.songs, default_ids=defaults, profile=PROFILE)
        target = _calculate_v2_from_chart(self.songs[1, 4], accuracy_per=row['target_accuracy'],
                                         bad_per=row['target_bad_rate'], profile=PROFILE)
        expected = aggregate_topN_value_v2([r for r in base if r.song_id not in (1, 101)] + [target],
                                          'AI_rating', 20, full_score_refs=REFS)
        self.assertEqual(row['target_rating'], expected)

    def test_only_offered_oni_ura_and_no_unrateable_or_perfect_score(self):
        self.songs[27, 3] = chart(27, level=3)
        self.songs[1, 5] = chart(1, level=5)
        rows = self.run_rec(records=self.records + [record(27, level=3), record(1, level=5)],
                            available={(1, 4), (1, 5), (27, 3), (25, 4)}).rows
        self.assertEqual({(r['song_id'], r['level']) for r in rows}, {(1, 4), (1, 5)})
        self.assertEqual(self.run_rec(records=[record(1, 1)]).empty_reason, EmptyReason.NO_MATCH)
        self.assertEqual(self.run_rec(records=[]).empty_reason, EmptyReason.NO_SCORES)
        self.assertEqual(self.run_rec(available=set()).empty_reason, EmptyReason.NO_MATCH)
        for count in (0, 51):
            with self.assertRaises(ValueError):
                self.run_rec(limit=count)

    def test_sparse_and_high_rating_normalization_use_exact_core_and_are_deterministic(self):
        for records in (self.records[:2], self.records):
            refs = {'AI_rating': FullScoreRef(0, 20, 20)}
            result = self.run_rec(records=records, refs=refs)
            again = self.run_rec(records=list(reversed(records)), refs=refs)
            self.assertEqual(result, again)
            self.assertTrue(result.rows)
            base = compute_all_v2_from_userdata_records(records, song_map=self.songs, profile=PROFILE)
            for row in result.rows:
                target = _calculate_v2_from_chart(self.songs[row['song_id'], 4],
                    accuracy_per=row['target_accuracy'], bad_per=row['target_bad_rate'], profile=PROFILE)
                replaced = [r for r in base if r.song_id != row['song_id']] + [target]
                self.assertEqual(row['target_rating'], aggregate_topN_value_v2(
                    replaced, 'AI_rating', 20, full_score_refs=refs))
