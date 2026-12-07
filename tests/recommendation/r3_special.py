"""R3 specialist contracts at sparse, full, returning-player and public boundaries."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taiko_bot.portfolio import r3_special as spec
from taiko_bot.portfolio.contracts import ChartContext, PlayerSnapshot
from taiko_bot.portfolio.r3_special_inputs import reference
from taiko_bot.portfolio.makina_display import card, valid_card

DECISION = '2026-12-06T18:45:00+08:00'
HASH = '1' * 64


class SpecialistTests(unittest.TestCase):
    def test_reference_counts_and_independence(self):
        for n, scope in [(0, None), (1, 'single'), (3, 'sparse'), (5, 'local'),
                         (10, 'broad'), (19, 'broad'), (20, 'full'), (21, 'full')]:
            stats = [SimpleNamespace(song_id=i, level=4, score=1, accuracy=.93, bad_rate=.01)
                     for i in range(n)]
            records = {(i, 4): {'highscore_datetime':'2026-12-02 01:01:00'} for i in range(n)}
            ref = reference(stats, 'score', {}, records, DECISION)
            self.assertEqual(ref and ref['coverage'], scope)
            if n:
                self.assertEqual(ref['count'], min(20, n))
                self.assertEqual(ref['confidence'], '中' if n >= 10 else '有限')
                self.assertEqual(ref['validUntil'], '2027-06-01T00:00:00+08:00' if n >= 10 else None)
                same = reference(stats, 'score', dict.fromkeys(range(n), 1), records, DECISION)
                self.assertEqual(same['families'], 1)
                self.assertEqual(same['confidence'], '有限')
                stale = reference(stats, 'score', {}, dict.fromkeys(records, {'highscore_datetime':'2020-01-01'}), DECISION)
                self.assertIn('historical_reference', stale['cautions'])

    def test_v1_sparse_requires_real_performance_and_local_load(self):
        from unittest.mock import patch
        from taiko_bot.portfolio.r3_special_inputs import Inputs
        stats = [SimpleNamespace(song_id=i, level=4, rating=0, speed=0, accuracy=.6,
                                 bad=40, good=0, great=60) for i in range(3)]
        records = {(i, 4): {} for i in range(3)}
        model = dict.fromkeys(records, {})
        entries = {f'song:{i}:course:4':dict(stars=7, timing=dict(whole=dict(peak4sHz=8))) for i in range(4)}
        def evaluate(rows):
            return spec._v1_references(rows, 'speed', model, [], entries, {}, records, DECISION)
        self.assertEqual(evaluate(stats), ([], None))
        for stat in stats:
            stat.rating, stat.speed, stat.accuracy = 6, 7, .97
        for size in [1, 3]:
            with patch.object(spec.v1, '_get_song_indicator_value', return_value=7):
                _, ref = evaluate(stats[:size])
            key, cid = (3, 4), 'song:3:course:4'
            target = entries[cid]
            target.update(sourceHash=HASH, stars=7)
            charts = {cid:ChartContext(cid, 's3', 'Title', 4, 7, None, {}, {})}
            inputs = Inputs(None, [], records, set(), {key})
            row = dict(song_id=3, level=4, is_unplayed=True, is_in_strict_range=True,
                       indicator_deviation_percent=-.02, song_indicator=6.86, reference_indicator=7,
                       rating_indicator=7, recommend_score=1)
            def choose():
                return spec._single('v1', [row], ref, 'speed', '高速处理', charts, entries, {}, inputs, {})
            with patch.object(spec, '_structure', return_value='局部高速段'):
                action, = choose()
                self.assertEqual(action['evidence']['confidence'], '有限')
                self.assertEqual(action['kind'], 'train_high_speed_processing')
                target['stars'] = 10
                self.assertEqual(choose(), [])
                target['stars'] = 7
                row['rating_indicator'] = 7.1
                self.assertEqual(choose(), [])
                row.update(rating_indicator=7, is_unplayed=False, accuracy=.9)
                records[key] = {}
                self.assertEqual(choose()[0]['evidence']['details']['playState'], 'recorded')
                records[key] = {'stage_cnt': 1}
                self.assertEqual(choose()[0]['evidence']['details']['playState'], 'played')

    def test_shared_v2_results_match_independent_command_at_all_reference_sizes(self):
        from sakura_taiko_core.models.calculation import V2SongData
        from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records
        from taiko_bot.portfolio.specialist_p2_profile import PROFILE, V2_AXES

        songs = {(i, 4): V2SongData(i, 4, f'chart {i}', 100, 8, 8, 8, 8, 8, 8, 8, 8)
                 for i in range(1, 46)}
        for size in (0, 1, 3, 5, 10, 19, 20):
            records = [dict(song_no=i, level=4, good_cnt=99, ok_cnt=1, ng_cnt=0)
                       for i in range(1, size+1)]
            stats = compute_all_v2_from_userdata_records(records, song_map=songs, profile=PROFILE)
            self.assertEqual(len(stats), size)
            for label, _ in V2_AXES.values():
                args = (records, songs, set(songs), {}, PROFILE, label)
                command = spec.v2.candidates(*args)
                shared = spec.v2.candidates(*args, results=stats)
                self.assertEqual(shared, command)
                rows = spec.v2.select(shared, 6, spec.v2.window_for(label)).rows
                self.assertEqual(len(rows), 6 if size else 0)
                self.assertTrue(all(row['song_id'] > size for row in rows))

    def test_fusion_keeps_alternative_goals_and_source_balance(self):
        def row(i, axis):
            return dict(chart_id=str(i), family=str(i), goal=axis, reason=axis,
                        evidence=dict(confidence='中', details=dict(dimension=axis)),
                        weak_dimensions=['rhythm'] if axis=='rhythm' else [])
        inputs = {('deep', 'rhythm'):[row(1, 'rhythm'), row(2, 'rhythm')],
                  ('v2', 'burst'):[row(1, 'burst'), row(3, 'burst')],
                  ('v1', 'speed'):[row(i, 'speed') for i in range(1, 60)]}
        fused = spec._fuse(inputs)
        self.assertEqual(len(fused), len({a['family'] for a in fused}))
        self.assertEqual({a['evidence']['details']['algorithm'] for a in fused[:3]},
                         {'v1','v2','deep'})
        first = fused[0]
        self.assertEqual(first['goal'], 'rhythm')
        self.assertEqual({a['dimension'] for a in first['evidence']['details']['alternativeGoals']},
                         {'speed', 'burst'})

    def test_public_exploration_needs_publication_and_bound_structure(self):
        index, charts = {}, []
        for i in range(7):
            cid = f'song:{i}:course:1'
            chart = ChartContext(cid, f'family:{i // 2}', 'Sample', 1, 1, None, {}, {})
            charts.append(chart)
            index[cid] = dict(id=cid, sourceHash=HASH, notes=20, timing=dict(notes=20, sourceHash=HASH,
                              practiceBars=5, whole=dict(stable=.6, peak4sHz=1.0)))
        index[charts[-1].chart_id]['timing']['sourceHash'] = '2' * 64
        snapshot = PlayerSnapshot('p', 'f', 'c', DECISION, tuple(charts), {})
        args = ('.', index, ({},{},{},{}), {}, {}, set(), [])
        result = spec.generate(snapshot, {'songs':[]}, *args)
        self.assertEqual(len(result), 3)
        self.assertEqual(len({a['family'] for a in result}), 3)
        self.assertEqual(spec.generate(snapshot, {'songs':[], '_r3InputRows':1}, *args), [])
        self.assertEqual(spec.generate(snapshot, {'songs':[]}, *args, arm='S4'), [])
        for a in result:
            self.assertEqual(a['kind'], 'explore_chart')
            self.assertFalse(a['weak_dimensions'])
            self.assertFalse(a['evidence']['b4'])
            self.assertTrue(valid_card(card(a)))
            self.assertIsNone(card(a)['trainingStage'])


if __name__ == '__main__':
    unittest.main()
