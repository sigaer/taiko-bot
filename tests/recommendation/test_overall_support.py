"""Check the existing V2 command against its original tier / gain order."""
from dataclasses import replace
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sakura_taiko_core.models.calculation import V2SongData, FullScoreRef
from taiko_bot.overall_rating_recommendation import recommend
from taiko_bot.runtime.player import dimension_rec


class PersonalSupportTests(unittest.TestCase):
    def setUp(self):
        # Three independent stronger references, 17 B20 entries without
        # comparable six-axis evidence, then one chart just below the line.
        self.songs = {}
        self.records = []
        for i in range(1, 22):
            demand = 8 if i <= 3 or i == 21 else 12
            self.songs[i, 4] = V2SongData(i, 4, str(i), 1000, 8, 8, 8, *([demand]*5))
            misses = 5 if i <= 3 else 30 if i <= 20 else 38
            self.records.append(dict(song_no=i, level=4, good_cnt=1000-misses,
                                     ng_cnt=misses, high_score=950000))
        self.refs = {'AI_rating': FullScoreRef(14, 16, 16)}

    def rec(self, *, limit=20, defaults=None, profile='center'):
        return recommend(self.records, self.songs, set(self.songs), defaults or {},
                         'v2-' + profile + '-20261010', self.refs, limit)

    def original_order(self, **kwargs):
        # The fixtures contain at most 22 charts. Sort the complete pool
        # before truncation, without needing a second production ranking mode.
        full = self.rec(limit=50, **kwargs)
        rows = sorted(full.rows, key=lambda r: (r['tier'], -r['rating_gain'], r['song_id'], r['level']))
        return replace(full, rows=rows[:20])

    def test_outside_can_enter_without_new_or_modified_targets(self):
        for profile in ('center', 'client'):
            original = self.original_order(profile=profile)
            full = self.rec(limit=50, profile=profile)
            revised = self.rec(profile=profile)
            self.assertNotIn(21, [r['song_id'] for r in original.rows])
            self.assertIn(21, [r['song_id'] for r in revised.rows])
            self.assertEqual(len(revised.rows), len(original.rows))
            self.assertEqual(revised.current_rating, original.current_rating)
            self.assertEqual(revised.rows, full.rows[:20])
            self.assertTrue(all(r['rating_gain'] > 0 for r in revised.rows))
            self.assertEqual(self.rec(limit=5, profile=profile).rows, revised.rows[:5])

    def test_two_point_stretch_does_not_displace_a_better_half_point_goal(self):
        self.records[-1].update(good_cnt=951, ng_cnt=49)
        rows = self.rec(limit=50).rows
        stretch = next(r for r in rows if r['song_id'] == 21)
        self.assertEqual(stretch['accuracy_step'], .02)
        easier = [r for r in rows if r['accuracy_step'] == .005
                  and r['rating_gain'] > stretch['rating_gain']]
        self.assertTrue(easier)
        self.assertTrue(all(rows.index(r) < rows.index(stretch) for r in easier))

    def test_no_evidence_for_one_axis_or_below_reference_preserves_baseline(self):
        chart = self.songs[21, 4]
        self.songs[21, 4] = replace(chart, stamina=14)
        self.assertEqual(self.rec(), self.original_order())
        self.songs[21, 4] = chart
        self.records[-1]['high_score'] = 759999
        self.assertEqual(self.rec(), self.original_order())
        self.records[-1]['high_score'] = 760000
        self.assertNotEqual(self.rec(), self.original_order())

    def test_duplicate_aliases_and_sparse_inputs_are_not_extra_witnesses(self):
        self.songs[22, 4] = replace(self.songs[20, 4], song_id=22)
        self.records.append(dict(self.records[19], song_no=22))
        aliases = {1: 1, 2: 1}
        self.assertEqual(self.rec(defaults=aliases), self.original_order(defaults=aliases))
        self.records = self.records[:12]
        self.assertEqual(self.rec(), self.original_order())

    def test_no_backup_references_from_other_courses(self):
        self.songs[3, 5] = replace(self.songs.pop((3, 4)), level=5)
        self.records[2]['level'] = 5
        self.assertEqual(self.rec(), self.original_order())

    def test_center_entry_uses_current_snapshot_and_regional_filter(self):
        root = dimension_rec.__package__ + '.center.'
        snapshot = SimpleNamespace(revision='synthetic', song_map=self.songs)
        bindings = {
            root + 'taikob_v2_data': SimpleNamespace(load_v2_snapshot=lambda: snapshot),
            root + 'recommendation_support.duplicate_versions': SimpleNamespace(SONG_DATA_PATH='synthetic'),
            root + 'recommendation_support.taiko_domain_adapter': SimpleNamespace(identity_inputs=lambda: ({}, {})),
            root + 'taikob_v2': SimpleNamespace(_calc_full_score_refs_for_snapshot=lambda rev, songs: self.refs),
        }
        regional = SimpleNamespace(charts=set(self.songs), songs={i: {'level_4': 9} for i, _ in self.songs})
        with patch.dict(sys.modules, bindings), patch.object(dimension_rec, 'read_catalog', return_value=regional):
            req = dimension_rec.parse_v2('v2')
            rows = dimension_rec.recommend(self.records, req, 'center').rows
            self.assertIn(21, [r['song_id'] for r in rows])
            self.assertTrue(all(r['stars'] == 9 for r in rows))
            for tail in ('v2 综合 20', 'v2 综合Rating', 'v2 rating'):
                alias = dimension_rec.parse_v2(tail)
                self.assertEqual(dimension_rec.recommend(self.records, alias, 'center').rows, rows)
            regional.charts.remove((21, 4))
            filtered = dimension_rec.recommend(self.records, req, 'center')
            self.assertNotIn(21, [r['song_id'] for r in filtered.rows])

    def test_original_syntax_only(self):
        parse = dimension_rec.parse_v2
        self.assertEqual(parse('v2'), parse('v2 综合 20'))
        self.assertEqual(parse('v2 rating 8').limit, 8)
        self.assertIsInstance(parse('v2 综合 51'), dimension_rec.CommandResult)
        for name in ('体力', '手速', '爆发', '精度', '节奏', '复合'):
            self.assertEqual(parse(f'v2 {name} 10'), dimension_rec.DimensionRequest(dimension=name, limit=10))
        self.assertIsNone(parse('换一批'))
        self.assertIsInstance(parse('v2 拓展'), dimension_rec.CommandResult)
        self.assertEqual(parse('v2 拓展 20'), parse('v2 无效参数'))
