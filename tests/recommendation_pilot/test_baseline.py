import hashlib
import json
from pathlib import Path
import unittest
from sakura_taiko_core.recommendation import candidates, center, selection
from sakura_taiko_core.dimension.v1 import compute_AD_AE_AF_AG, compute_six_dims
from fixtures import catalog, records

DIMS = ('rating', 'daigouryoku', 'stamina', 'speed', 'accuracy_power', 'rhythm', 'complex')


def baseline_cases():
    cfg = catalog()
    for variant in range(6):
        inputs = records(variant)
        stats, songs, table = candidates.build_all_stats_from_records(inputs, cfg, default_ids={})
        for dim in DIMS:
            rows = candidates.recommend_songs(stats, songs, table, dim, 20,
                default_ids={}, cn_available_chart_keys={(x['id'], x['level']) for x in songs.values()})
            yield dict(case=f'v{variant}-{dim}', dimension=dim, variant=variant,
                       inputSha256=hashlib.sha256(json.dumps([cfg, inputs], sort_keys=True).encode()).hexdigest(), rows=rows)


class BaselineTests(unittest.TestCase):
    def test_frozen_core_hashes_and_m0_outputs(self):
        root = Path(__file__).resolve().parents[2]
        manifest = json.loads((root / 'docs/recommendation-pilot/m0-golden.json').read_text())
        for name, expected in manifest['sourceHashes'].items():
            self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), expected, name)
        actual = {c['case']: hashlib.sha256(json.dumps(c['rows'], sort_keys=True).encode()).hexdigest() for c in baseline_cases()}
        self.assertEqual(actual, manifest['outputHashes'])

    def test_raw_and_scaled_metrics_remain_explicitly_distinct(self):
        song = catalog()['songs']['1']
        metrics = compute_AD_AE_AF_AG(song)
        dims = compute_six_dims(10, 10, 10, metrics)
        self.assertAlmostEqual(dims['体力'] ** 2, 10 * metrics.stamina * 15.5 / 100)
        self.assertEqual(candidates._get_song_indicator_value(song, 'stamina', []), metrics.stamina)
        self.assertGreater(metrics.stamina, dims['体力'])

    def test_median_strict_interval_identity_and_availability(self):
        for case in baseline_cases():
            rows = case['rows']
            self.assertTrue(rows)
            self.assertEqual(len(rows), len({(r['song_id'], r['level']) for r in rows}))
            for row in rows:
                median = row['reference_indicator']
                self.assertEqual(row['is_in_strict_range'], .9 * median <= row['song_indicator'] <= 1.05 * median)
        cfg = catalog(); stats, songs, table = candidates.build_all_stats_from_records(records(), cfg, default_ids={})
        self.assertEqual(candidates.recommend_songs(stats, songs, table, cn_available_chart_keys={(99999, 4)}), [])

    def test_duplicate_versions_use_one_candidate_identity(self):
        cfg = catalog(); cfg['songs']['49'] = dict(cfg['songs']['48'], id=49)
        defaults = {48: 48, 49: 48}
        stats, songs, table = candidates.build_all_stats_from_records(records(), cfg, default_ids=defaults)
        rows = candidates.recommend_songs(stats, songs, table, limit=50, default_ids=defaults)
        self.assertLessEqual(sum(r['song_id'] in (48,49) for r in rows), 1)

    def test_completed_fc_df_and_score_targets_filtered(self):
        for func, entry in [(center._build_full_combo_row, {'full_combo_cnt': 1}),
                            (center._build_full_combo_row, {'dondaful_combo_cnt': 1}),
                            (center._build_dondaful_row, {'dondaful_combo_cnt': 1})]:
            self.assertIsNone(func(chart={}, entry=entry, profile=None, feature={}))
        chart = dict(id=1, level=4, rating_scores={'ziya': 900000})
        actual = selection.build_reach_candidates([chart], {(1,4): {'high_score': 900000}},
            {}, {}, set(), {(1,4): {'const':8}}, {}, 'ziya', None)
        self.assertEqual(actual, [])
