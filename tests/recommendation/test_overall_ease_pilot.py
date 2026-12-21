"""The V2 ease pilot against a full Core recomputation and the unchanged control."""
from copy import deepcopy
from dataclasses import replace
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sakura_taiko_core.models.calculation import FullScoreRef, V2SongData
from sakura_taiko_core.rating.v2 import (
    V2_COL_TO_ATTR, V2_DIM_COLUMNS, _calculate_v2_from_chart, aggregate_topN_value_v2,
)
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
from taiko_bot import overall_rating_recommendation as control
from taiko_bot.recommendation_pilot import ease_v2, ease_v2_bot, host

PROFILE = 'v2-center-20261010'
REFS = {'AI_rating': FullScoreRef(14, 16, 16)}
DEMANDS = ('stamina', 'handspeed', 'burst', 'complex', 'rhythm')


def chart(song_id, constant, **demands):
    values = [demands.get(name, constant) for name in DEMANDS]
    return V2SongData(song_id, 4, f'Song {song_id}', 1000, constant, constant, constant, *values)


def record(song_id, accuracy):
    oks = 2000 - round(accuracy * 2000)
    return dict(song_no=song_id, level=4, good_cnt=1000 - oks, ok_cnt=oks, ng_cnt=0, high_score=900000)


class Fixture(unittest.TestCase):
    def setUp(self):
        # 1-11: the bulk of the Top20 at 96%. 12-20: nine strong results; the
        # weakest of them sets the player's reach in every dimension.
        self.songs = {(i, 4): chart(i, 9 + .05 * i) for i in range(1, 12)}
        self.records = [record(i, .96) for i in range(1, 12)]
        for i in range(12, 21):
            self.songs[i, 4] = chart(i, 9 + .05 * i, **dict.fromkeys(DEMANDS, 12.))
            self.records.append(record(i, .985))
        self.add(21, 9.6, .93)                # weak old best on a chart of a familiar constant
        self.add(22, 9.0, .955)               # just below the list
        self.add(25, 9.5, .996)               # only a near-perfect run would add Rating
        self.add(26, 9.6)                     # unplayed, with comparable results
        self.add(27, 9.6, .93, stamina=18.)   # as 21, but far beyond the stamina shown
        self.add(28, 11.)                     # unplayed, nothing comparable
        self.add(29, 9.5, .70)                # played below the V2 floor
        self.add(30, 6., .96)                 # cannot reach the list at all
        self.available = set(self.songs)

    def add(self, song_id, constant, accuracy=None, **demands):
        self.songs[song_id, 4] = chart(song_id, constant, **demands)
        if accuracy is not None:
            self.records.append(record(song_id, accuracy))

    def run_pilot(self, limit=50, defaults=None):
        return ease_v2.recommend(self.records, self.songs, self.available, defaults or {},
                                 PROFILE, REFS, limit)


class EasePilotTests(Fixture):
    def test_each_goal_is_the_lowest_accuracy_worth_the_gain(self):
        before = deepcopy((self.records, self.songs, self.available))
        result = self.run_pilot()
        base = compute_all_v2_from_userdata_records(self.records, song_map=self.songs, profile=PROFILE)
        aggregate = lambda rows: aggregate_topN_value_v2(rows, 'AI_rating', 20, full_score_refs=REFS)
        self.assertEqual(result.current_rating, aggregate(base))

        def scenario(row, accuracy):
            return _calculate_v2_from_chart(self.songs[row['song_id'], 4], accuracy_per=accuracy,
                                            bad_per=0, profile=PROFILE)

        def gain(row, accuracy):
            return (aggregate([r for r in base if r.song_id != row['song_id']] + [scenario(row, accuracy)])
                    - result.current_rating)

        # Reach in a dimension is the player's ninth-best result in it.
        self.assertEqual(ease_v2.REACH_RANK, 9)
        reach = {name: sorted((getattr(r, V2_COL_TO_ATTR[name]) for r in base), reverse=True)[8]
                 for name in V2_DIM_COLUMNS}

        self.assertTrue(result.rows)
        for row in result.rows:
            self.assertAlmostEqual(row['rating_gain'], gain(row, row['target_accuracy']))
            self.assertGreaterEqual(row['rating_gain'], ease_v2.GAIN)
            self.assertLess(gain(row, row['target_accuracy'] - 1 / 2000), ease_v2.GAIN)
            self.assertGreater(row['target_accuracy'], row['accuracy'] or 0)
            self.assertLessEqual(row['target_accuracy'], row['ability_accuracy'] + 1e-9)
            self.assertEqual(row['within_reach'], row['tightest_margin'] >= 0)
            target = scenario(row, row['target_accuracy'])
            margins = {name: max(-1, 1 - getattr(target, V2_COL_TO_ATTR[name]) / reach[name])
                       for name in V2_DIM_COLUMNS}
            self.assertAlmostEqual(row['tightest_margin'], min(margins.values()))
            self.assertAlmostEqual(row['dimension_ease'], sum(margins.values()) / 6)
        self.assertEqual(before, (self.records, self.songs, self.available))

    def test_goals_beyond_shown_ability_are_left_out_not_demoted(self):
        result = self.run_pilot()
        chosen = {row['song_id'] for row in result.rows}
        self.assertEqual({row['song_id'] for row in result.rows if row['within_reach']},
                         set(range(1, 12)) | {21, 22, 26})
        self.assertEqual(chosen, set(range(1, 18)) | {21, 22, 26})   # 12-17 fill the list to 20
        self.assertEqual((result.eligible, result.filled), (20, 6))
        self.assertEqual(result.excluded, {
            ease_v2.ACCURACY: 4,         # 18, 19, 20 and 25
            ease_v2.DIMENSION: 1,        # 27, furthest past the ninth best and not needed as fill
            ease_v2.NO_COMPARABLE: 1,    # 28
            ease_v2.NO_VALID_RESULT: 1,  # 29
            ease_v2.NO_GAIN: 1})         # 30
        # The control still offers the near-perfect goals this pilot refuses.
        offered = {row['song_id'] for row in control.recommend(
            self.records, self.songs, self.available, {}, PROFILE, REFS, 50).rows}
        self.assertTrue({18, 19, 20, 25} <= offered)

    def test_one_dimension_out_of_reach_is_enough(self):
        self.assertNotIn(27, {row['song_id'] for row in self.run_pilot().rows})
        self.songs[27, 4] = replace(self.songs[27, 4], stamina=9.6)
        rows = {row['song_id']: row for row in self.run_pilot().rows}
        self.assertTrue(rows[27]['within_reach'])
        self.assertEqual(rows[27]['target_accuracy'], rows[21]['target_accuracy'])

    def test_a_short_list_is_filled_with_the_charts_least_beyond_reach(self):
        result = self.run_pilot()
        within = [row for row in result.rows if row['within_reach']]
        fill = [row for row in result.rows if not row['within_reach']]
        # Everything within reach comes first; the fill follows, least overshoot first.
        self.assertEqual(result.rows, within + fill)
        self.assertEqual(within, sorted(within, key=lambda r: (-r['ease'], r['song_id'], r['level'])))
        self.assertEqual(len(within) + len(fill), ease_v2.FILL_TO)
        margins = [row['tightest_margin'] for row in fill]
        self.assertEqual(margins, sorted(margins, reverse=True))
        self.assertTrue(all(margin < 0 for margin in margins))
        # 27 passes its reach by more than any of them and is the one left out.
        with patch.object(ease_v2, 'FILL_TO', 50):
            everything = self.run_pilot()
        self.assertEqual(everything.rows[:20], result.rows)
        self.assertEqual([row['song_id'] for row in everything.rows[20:]], [27])
        self.assertEqual(everything.excluded[ease_v2.DIMENSION], 0)
        # Enough within reach: nothing beyond it is added.
        for wanted, filled in ((14, 0), (5, 0), (16, 2)):
            with patch.object(ease_v2, 'FILL_TO', wanted):
                partial = self.run_pilot()
            self.assertEqual(partial.filled, filled)
            self.assertEqual(partial.rows, result.rows[:14 + filled])
            self.assertEqual(partial.excluded[ease_v2.DIMENSION], 7 - filled)

    def test_a_margin_far_past_reach_is_floored(self):
        self.songs[27, 4] = replace(self.songs[27, 4], stamina=40.)
        with patch.object(ease_v2, 'FILL_TO', 50):
            row = self.run_pilot().rows[-1]
        self.assertEqual((row['song_id'], row['tightest_dimension'], row['tightest_margin']), (27, '体力', -1.))
        self.assertGreater(row['dimension_ease'], -1)

    def test_hard_charts_are_candidates_and_comparable_results(self):
        # An unplayed Hard chart with the constants of 26 is the same goal as 26.
        self.songs[40, 3] = replace(self.songs[26, 4], song_id=40, level=3, title='Song 40')
        self.available.add((40, 3))
        rows = {(row['song_id'], row['level']): row for row in self.run_pilot().rows}
        self.assertTrue(rows[40, 3]['is_unplayed'] and rows[40, 3]['within_reach'])
        self.assertEqual(rows[40, 3]['target_accuracy'], rows[26, 4]['target_accuracy'])
        # Easy and Normal are outside the V2 Rating and are never offered.
        self.songs[41, 2] = replace(self.songs[26, 4], song_id=41, level=2)
        self.available.add((41, 2))
        self.assertNotIn(41, {row['song_id'] for row in self.run_pilot().rows})
        # The control still offers Oni and Ura only.
        offered = control.recommend(self.records, self.songs, self.available, {}, PROFILE, REFS, 50).rows
        self.assertEqual({row['level'] for row in offered}, {4})
        # Hard results count as comparable: 28 has none near its constant until five are added.
        self.assertEqual(self.run_pilot().excluded[ease_v2.NO_COMPARABLE], 1)
        for song_id in range(50, 55):
            self.songs[song_id, 3] = replace(chart(song_id, 11.), level=3)
            self.records.append({**record(song_id, .76), 'level': 3})
        self.assertEqual(self.run_pilot().excluded[ease_v2.NO_COMPARABLE], 0)

    def test_ability_is_a_stretched_best_or_the_median_of_comparable_results(self):
        ability = ease_v2.ability_accuracy
        self.assertAlmostEqual(ability(.90, []), .92)
        self.assertAlmostEqual(ability(.99, []), .995)     # half of the remaining errors
        self.assertAlmostEqual(ability(.996, []), .998)    # never a full-accuracy goal by itself
        self.assertAlmostEqual(ability(.90, [.97] * 5), .97)
        self.assertAlmostEqual(ability(.97, [.90] * 5), .985)
        self.assertEqual(ability(None, [.95, .96, .97, .98, .99]), .97)
        self.assertIsNone(ability(None, [.97] * 4))
        rows = {row['song_id']: row for row in self.run_pilot().rows}
        self.assertTrue(rows[26]['is_unplayed'])
        self.assertIsNone(rows[26]['accuracy'])
        self.assertEqual(rows[26]['ability_accuracy'], .96)
        self.assertAlmostEqual(rows[21]['ability_accuracy'], .9725)  # comparable results outweigh the old 93%

    def test_order_is_ease_alone_and_count_only_truncates(self):
        result = self.run_pilot()
        within = [row for row in result.rows if row['within_reach']]
        self.assertEqual(within, sorted(within, key=lambda r: (-r['ease'], r['song_id'], r['level'])))
        for row in result.rows:
            self.assertAlmostEqual(row['ease'], (row['accuracy_ease'] + row['dimension_ease']) / 2)
            self.assertAlmostEqual(row['accuracy_ease'],
                                   1 - (1 - row['ability_accuracy']) / (1 - row['target_accuracy']))
        short = self.run_pilot(limit=3)
        self.assertEqual(short.rows, result.rows[:3])
        self.assertEqual(short.eligible, result.eligible)
        for count in (0, 51):
            with self.assertRaises(ValueError):
                self.run_pilot(limit=count)
        self.records = []
        self.assertEqual(self.run_pilot().rows, [])

    def test_duplicate_versions_are_one_chart_under_the_default_id(self):
        self.songs[109, 4] = replace(self.songs[9, 4], song_id=109)
        self.available.add((109, 4))
        result = self.run_pilot(defaults={9: 9, 109: 9})
        ids = [row['song_id'] for row in result.rows]
        self.assertEqual(ids.count(9), 1)
        self.assertNotIn(109, ids)
        self.assertEqual(len(ids), len(self.run_pilot().rows))

    def test_control_ranking_is_unchanged_by_the_pilot(self):
        arguments = (self.records, self.songs, self.available, {}, PROFILE, REFS, 20)
        before = control.recommend(*arguments)
        self.run_pilot()
        self.assertEqual(control.recommend(*arguments), before)


class EasePilotBotTests(Fixture):
    def inputs(self):
        regional = SimpleNamespace(charts=self.available,
                                   songs={i: {'level_4': 9} for i, _ in self.songs})
        return self.songs, regional, {}, REFS

    def test_command_is_off_by_default_and_reads_nothing(self):
        with patch.dict(os.environ), patch.object(ease_v2_bot, 'center_inputs') as inputs:
            os.environ.pop('TAIKO_V2_EASE_PILOT', None)
            os.environ.pop('TAIKO_RECOMMENDATION_PILOT', None)
            for tail in ('试点 v2', '试点 V2 5'):
                self.assertEqual(host.handle(tail, actor='a', principal='p', current={'songs': self.records},
                                             profile='center', verify=self.fail), ease_v2_bot.DISABLED)
            # The older pilots keep their own switch and message.
            self.assertEqual(host.handle('试点 M0 综合', actor='a', principal='p', current={},
                                         profile='center', verify=self.fail), '推荐试点尚未启用；原推荐命令仍可使用。')
            inputs.assert_not_called()

    def test_enabled_command_lists_goals_beside_their_control_place(self):
        verified = []
        with patch.dict(os.environ, {'TAIKO_V2_EASE_PILOT': '1'}), \
                patch.object(ease_v2_bot, 'center_inputs', side_effect=self.inputs):
            text = host.handle('试点 V2 4', actor='a', principal='p', current={'songs': self.records},
                               profile='center', verify=lambda: verified.append(1))
            self.assertEqual(host.handle('试点 v2', actor='a', principal='p', current={'songs': self.records},
                                         profile='client', verify=self.fail), ease_v2_bot.DISABLED)
            for tail in ('试点 v2 0', '试点 v2 21', '试点 v2 综合', '试点 v2 3 4'):
                self.assertEqual(ease_v2_bot.handle(tail, current={}, verify=self.fail), ease_v2_bot.USAGE)
            empty = ease_v2_bot.handle('试点 v2', current={'songs': []}, verify=lambda: None)
        self.assertEqual(verified, [1])
        lines = text.splitlines()
        self.assertIn('原推荐不变', lines[0])
        self.assertEqual(sum(line[:2] in ('1.', '2.', '3.', '4.') for line in lines), 4)
        first = self.run_pilot(limit=1).rows[0]
        self.assertIn(f"Song {first['song_id']}（鬼 9★，ID {first['song_id']}）", lines[2])
        self.assertIn(f"精度 96.00% → {first['target_accuracy'] * 100:.2f}%", lines[3])
        self.assertIn('原 v2 第 ', text)
        self.assertIn('共 20 首候选，显示 4 首', text)
        self.assertIn('所需精度超出已有实绩 4', text)
        self.assertIn('六维要求超出已有实绩 1', text)
        self.assertEqual(lines[-1], '目标只供练习参考，不是成功率估计。')
        self.assertIn('暂时没有', empty)

    def test_hard_charts_of_shelf_songs_are_offered_to_the_pilot_only(self):
        shelf = SimpleNamespace(charts={(1, 4), (2, 4), (2, 5)},
                                songs={1: {'level_3': 5, 'level_4': 8}, 2: {'level_3': '-', 'level_4': 9},
                                       3: {'level_4': 7}})
        self.assertEqual(ease_v2_bot.offered(shelf), {(1, 3), (1, 4), (2, 4), (2, 5)})
        self.assertEqual(shelf.charts, {(1, 4), (2, 4), (2, 5)})
        self.songs[26, 3] = replace(self.songs[26, 4], level=3)

        def inputs():
            songs, regional, defaults, refs = self.inputs()
            regional.songs[26]['level_3'] = 7
            return songs, regional, defaults, refs

        with patch.dict(os.environ, {'TAIKO_V2_EASE_PILOT': '1'}), \
                patch.object(ease_v2_bot, 'center_inputs', side_effect=inputs), \
                patch.object(control, 'recommend', wraps=control.recommend) as original:
            text = ease_v2_bot.handle('试点 v2 20', current={'songs': self.records}, verify=lambda: None)
        self.assertIn('Song 26（松 7★，ID 26）', text)
        self.assertIn('Song 26（鬼 9★，ID 26）', text)
        self.assertEqual(original.call_args.args[2], self.available)   # the shelf list as it was
        self.assertNotIn((26, 3), self.available)

    def test_unplayed_goal_and_absence_from_the_control_are_stated(self):
        result = self.run_pilot()
        only = replace(result, rows=[row for row in result.rows if row['song_id'] == 26])
        text = ease_v2_bot.render(only, [], {})
        self.assertIn('Song 26（鬼，ID 26）', text)
        self.assertIn('精度 未游玩 → ', text)
        self.assertIn('原 v2 未入选', text)
        # A fill row is listed like any other, with its real margin and no marker.
        row = next(row for row in result.rows if not row['within_reach'])
        lines = ease_v2_bot.render(replace(result, rows=[row]), [], {}).splitlines()
        self.assertEqual(lines[2], f"1. Song {row['song_id']}（鬼，ID {row['song_id']}）")
        self.assertRegex(lines[3], r'（最紧 \S+ -\d+%）')
        self.assertEqual(ease_v2_bot._share(-.004), '0%')

    def test_parse(self):
        self.assertEqual(ease_v2_bot.parse('试点 v2'), 10)
        self.assertEqual(ease_v2_bot.parse('试点 V2 20'), 20)
        for tail in ('试点', '试点 v2 x', '试点 v3', 'v2'):
            with self.assertRaises(ValueError):
                ease_v2_bot.parse(tail)


if __name__ == '__main__':
    unittest.main()
