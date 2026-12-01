"""Synthetic coordinate tests; no production or peer player data."""
from types import SimpleNamespace
import hashlib
import json
from pathlib import Path
import unittest

from fixtures import catalog, records
from sakura_taiko_core.rating.v1 import build_const_table, aggregate_topN_value
from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
from taiko_bot.recommendation_pilot.rating_mapping_r14 import (
    bot_rating_from_records, kernel_weight, map_rating_query, rating_contract, estimate_legacy_coordinate,
    validate_estimated_coordinate_mapping,
)


def snapshot(**kw):
    return SimpleNamespace(**dict(dict(rating_center=10.0, bandwidth=1.0,
                                      package_hashes_verified=True, sha256='a'*64), **kw))


class RatingMappingR14Tests(unittest.TestCase):
    def test_matching_formula_does_not_prove_matching_constants(self):
        result = map_rating_query(10.0, snapshot())
        self.assertTrue(result['formulaEquivalent'])
        self.assertFalse(result['queryEligible'])
        self.assertIn('rating_constants_equivalence_unverified', result['reasonCodes'])

    def test_exact_center_and_verified_constants(self):
        result = map_rating_query(10.0, snapshot(), constants_equivalent=True)
        self.assertEqual(result['status'], 'exact')
        self.assertEqual(result['kernelSupport'], [9.0, 11.0])
        self.assertTrue(result['queryMatched'])
        self.assertFalse(result['estimated'])

    def test_inside_support_does_not_mean_same_query(self):
        result = map_rating_query(10.5, snapshot(), constants_equivalent=True)
        self.assertFalse(result['queryEligible'])
        self.assertIn('single_center_cannot_reweight_query', result['reasonCodes'])

    def test_nearby_reference_is_opt_in_observed_source_not_estimated_query(self):
        result = map_rating_query(10.05, snapshot(), constants_equivalent=True,
                                  allow_nearby_reference=True)
        self.assertEqual(result['status'], 'nearby_source_reference')
        self.assertFalse(result['queryMatched'])
        self.assertFalse(result['estimated'])
        self.assertEqual(result['agentRatingCenter'], 10.0)
        self.assertEqual(result['botRating'], 10.05)
        self.assertFalse(map_rating_query(10.11, snapshot(), constants_equivalent=True,
                                         allow_nearby_reference=True)['queryEligible'])
        self.assertFalse(map_rating_query(10.05, snapshot(), allow_nearby_reference=True)['queryEligible'])

    def test_integrity_definition_and_kernel_revision_are_required(self):
        for snap, kwargs in ((snapshot(package_hashes_verified=False), {}),
                             (snapshot(bandwidth=2), {}),
                             (snapshot(), {'query_definition': 'v2'})):
            self.assertFalse(map_rating_query(10, snap, constants_equivalent=True, **kwargs)['queryEligible'])

    def test_nonfinite_bool_and_missing_coordinates_abstain(self):
        for value in (None, True, float('nan'), float('inf'), -1):
            self.assertFalse(map_rating_query(value, snapshot(), constants_equivalent=True)['queryEligible'])

    def test_published_kernel_strict_support(self):
        self.assertEqual(kernel_weight(10, 10), 1)
        self.assertEqual(kernel_weight(10.5, 10), .75)
        self.assertEqual(kernel_weight(9, 10), 0)
        self.assertEqual(kernel_weight(11, 10), 0)
        with self.assertRaises(ValueError):
            kernel_weight(True, 10)

    def test_contract_distinguishes_top20_aggregation_and_observation_range(self):
        contract = rating_contract()
        self.assertEqual(len(contract['weights']), 20)
        self.assertAlmostEqual(sum(contract['weights']), 1)
        self.assertIn('median', contract['aggregation'])
        self.assertIn('not a Rating interval', contract['rangeMeaning'])

    def test_query_uses_existing_core_no_second_formula(self):
        cfg = catalog()
        table = build_const_table(cfg['const_table']['const_to_score'])
        expected = _compute_results_from_userdata_records(records(), cfg, table,
                                                          collapse_duplicate_versions=False)
        self.assertEqual(bot_rating_from_records(records(), cfg, table),
                         aggregate_topN_value(expected, 'AI_rating', 20))
        self.assertIsNone(bot_rating_from_records([], cfg, table))

    def test_verified_formula_revision_still_matches_checked_in_core(self):
        root = Path(__file__).resolve().parents[2]
        files = {
            'rating/v1.py': '83abaa3c046a15bde771775babc77951414355e96146e29747eaea919b4acb58',
            'score/calculation.py': '99444c5eabef723d477635ef1f64862bbb4f8597496cc4e8086cc390198b6316',
            'chart/catalog.py': 'b0e078f417a84d9a737eb181920c2724115d3a548d55af6a90c50e7cd4c53736',
        }
        for path, expected in files.items():
            self.assertEqual(hashlib.sha256((root / 'packages/sakura-taiko-core/core' / path).read_bytes()).hexdigest(), expected)

    def test_legacy_replay_remains_estimated_with_exact_center(self):
        cfg = catalog()
        raw = json.dumps(cfg).encode()
        manifest = {'datasets': {'rating_structured_with_ids': dict(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())}}
        rating = bot_rating_from_records(records(), cfg, build_const_table(cfg['const_table']['const_to_score']))
        result = estimate_legacy_coordinate(records(), cfg, raw, snapshot(rating_center=rating),
                                            legacy_manifest=manifest, source_reference='synthetic candidate input')
        self.assertEqual(result['status'], 'estimated_coordinate')
        self.assertTrue(result['queryEligible'])
        self.assertTrue(result['estimated'])
        self.assertTrue(result['legacyCenterReproduced'])
        self.assertFalse(result['constantsEquivalent'])
        self.assertFalse(result['queryMatched'])
        self.assertEqual(result['personalReplay']['observedPerChartRatingDeltaRange'], [0, 0])
        self.assertEqual(len(result['inputRecordsSha256']), 64)
        self.assertTrue(validate_estimated_coordinate_mapping(result, snapshot(rating_center=rating)))
        self.assertFalse(validate_estimated_coordinate_mapping(dict(result, legacyConfigSha256='bad'), snapshot(rating_center=rating)))
        self.assertFalse(validate_estimated_coordinate_mapping(dict(result, estimated=False), snapshot(rating_center=rating)))
        bad = estimate_legacy_coordinate(records(), cfg, raw + b' ', snapshot(rating_center=rating),
                                         legacy_manifest=manifest, source_reference='synthetic candidate input')
        self.assertFalse(bad['queryEligible'])

    def test_legacy_candidate_must_reproduce_center_not_just_nearby(self):
        cfg = catalog()
        raw = json.dumps(cfg).encode()
        manifest = {'datasets': {'rating_structured_with_ids': dict(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())}}
        rating = bot_rating_from_records(records(), cfg, build_const_table(cfg['const_table']['const_to_score']))
        result = estimate_legacy_coordinate(records(), cfg, raw, snapshot(rating_center=rating+.01),
                                            legacy_manifest=manifest, source_reference='synthetic candidate input')
        self.assertFalse(result['queryEligible'])
