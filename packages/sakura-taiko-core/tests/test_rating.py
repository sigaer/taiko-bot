from dataclasses import asdict
import json
from pathlib import Path
import unittest
from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
from sakura_taiko_core.rating.v1 import build_const_table, aggregate_topN_value, calc_accuracy, calc_y
from sakura_taiko_core.rating.v2 import _calculate_v2_from_chart, _accuracy_for_profile
from sakura_taiko_core.models import V2SongData
from sakura_taiko_core.models import V2RatingResult
from sakura_taiko_core.rating.v2 import _calc_full_score_refs_for_snapshot, aggregate_topN_value_v2
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

FIXTURES=Path(__file__).parent/'fixtures'

class RatingTests(unittest.TestCase):
    def test_v1_model_calculation_and_six_dimensions_match_both_legacy_bots(self):
        for fixture in json.loads((FIXTURES/'rating-v1.json').read_text()):
            config=fixture['config']
            results=_compute_results_from_userdata_records(fixture['records'],config,build_const_table(config['const_table']['const_to_score']),
                collapse_duplicate_versions=fixture['collapse'],duplicate_groups=fixture['duplicateGroups'],default_ids={int(k):v for k,v in fixture['defaultIds'].items()})
            self.assertEqual([asdict(v) for v in results],fixture['expected'])
            for aggregate in fixture['aggregates']:
                with self.subTest(collapse=fixture['collapse'],aggregate=aggregate):
                    self.assertEqual(aggregate_topN_value(results[:aggregate['count']],aggregate['column'],aggregate['N']),aggregate['expected'])

    def test_v2_profiles_preserve_both_legacy_results_at_formula_boundaries(self):
        for fixture in json.loads((FIXTURES/'rating-v2.json').read_text()):
            with self.subTest(profile=fixture['profile'],accuracy=fixture['accuracy'],bad=fixture['bad'],constant=fixture['chart']['main_constant']):
                result=_calculate_v2_from_chart(V2SongData(**fixture['chart']),accuracy_per=fixture['accuracy'],bad_per=fixture['bad'],profile=fixture['profile'])
                self.assertEqual(asdict(result),fixture['expected'])

    def test_known_accuracy_split_is_explicit_and_unknown_profile_fails(self):
        self.assertAlmostEqual(_accuracy_for_profile(10,12,'v2-center-20261010'),11.09861228866811)
        self.assertAlmostEqual(_accuracy_for_profile(10,12,'v2-client-20261010'),10.954451150103322)
        with self.assertRaises(ValueError): _accuracy_for_profile(10,12,'unversioned')

    def test_v2_record_policy_selection_and_df_exceptions_match_each_legacy_bot(self):
        for fixture in json.loads((FIXTURES/'v2-records.json').read_text()):
            charts={(chart['song_id'],chart['level']):V2SongData(**chart) for chart in fixture['charts']}
            result=compute_all_v2_from_userdata_records(fixture['records'],song_map=charts,profile=fixture['profile'],default_ids={int(k):v for k,v in fixture['defaultIds'].items()})
            self.assertEqual([asdict(v) for v in result],fixture['expected'])

    def test_v2_top20_uses_explicit_full_score_references_and_preserves_legacy_weights(self):
        fixture=json.loads((FIXTURES/'v2-aggregation.json').read_text())
        charts=tuple(V2SongData(**chart) for chart in fixture['charts'])
        refs=_calc_full_score_refs_for_snapshot('synthetic-revision',charts)
        self.assertEqual({col:asdict(v) for col,v in refs.items()},fixture['refs'])
        results=[V2RatingResult(**row) for row in fixture['records']]
        for aggregate in fixture['aggregates']:
            self.assertEqual(aggregate_topN_value_v2(results[:aggregate['count']],aggregate['column'],aggregate['N'],full_score_refs=refs),aggregate['expected'])
        with self.assertRaises(ValueError): aggregate_topN_value_v2(results,'AI_rating',20)

    def test_accuracy_thresholds_do_not_mix_great_and_good(self):
        self.assertEqual(calc_accuracy(100,74,0,'comprehensive'),0)
        self.assertEqual(calc_accuracy(100,74,2,'comprehensive'),0.75)
        self.assertEqual(calc_accuracy(100,74,2,'great-only'),0.74)
        self.assertEqual(calc_y(1),15.5)
