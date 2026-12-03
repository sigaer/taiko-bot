import copy
import json
import tempfile
import unittest
from pathlib import Path
from taiko_bot.recommendation_pilot.cohort import parse_artifact, load_artifact, RATING_DEFINITION
from taiko_bot.recommendation_pilot.models import run_models
from fixtures import aggregate, model_rows


class CohortTests(unittest.TestCase):
    def lookup(self, data, **kw):
        return parse_artifact(data).lookup('synthetic:21:4', RATING_DEFINITION, 10,
                                         catalog_revision=kw.get('revision', 'synthetic-catalog-v1'))

    def test_strict_aggregate_privacy_at_all_levels(self):
        for location in ('root', 'row', 'identity', 'observed', 'position'):
            data = aggregate()
            target = {'root': data, 'row': data['rows'][0], 'identity': data['identities'][0],
                      'observed': data['rows'][0]['observed'], 'position': data['rows'][0]['ratingPosition']}[location]
            target['playerId'] = 'forbidden'
            with self.subTest(location=location), self.assertRaises(ValueError):
                parse_artifact(data)

    def test_reject_nan_counts_quantiles_and_undefined_ci(self):
        for field, value in [('effectiveSampleSize', float('nan')), ('distinctPlayerCount', True),
                             ('scoreQ25', 999999), ('coverage', 2), ('medianCI', None)]:
            data = aggregate(); data['rows'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): parse_artifact(data)

    def test_sample_uncertainty_and_coverage_gates(self):
        self.assertIsNotNone(self.lookup(aggregate()))
        for field, value in [('distinctPlayerCount', 29), ('effectiveSampleSize', 19),
                             ('coverage', .49), ('medianCI', [700000, 1100000]), ('scoreQ75', 1100000)]:
            data = aggregate(); row = data['rows'][0]; row[field] = value
            if field == 'distinctPlayerCount':
                row['effectiveSampleSize'] = 20; row['observed'] = dict(denominator=29, clear=20, fc=10, df=1)
            self.assertIsNone(self.lookup(data), field)

    def test_definition_revision_and_half_open_bins(self):
        data = aggregate()
        self.assertIsNone(self.lookup(data, revision='other'))
        artifact = parse_artifact(data)
        for position, definition in [(12, RATING_DEFINITION), (float('inf'), RATING_DEFINITION), (10, 'other')]:
            self.assertIsNone(artifact.lookup('synthetic:21:4', definition, position, catalog_revision='synthetic-catalog-v1'))

    def test_overlapping_bins_and_mapping_collisions_fail_closed(self):
        data = aggregate(); data['rows'].append(copy.deepcopy(data['rows'][0]))
        self.assertIsNone(self.lookup(data))
        for entry in [dict(songId=21, level=4, canonicalChartId='other'),
                      dict(songId=999, level=4, canonicalChartId='synthetic:21:4')]:
            data = aggregate(); data['identities'].append(entry)
            self.assertIsNone(parse_artifact(data).canonical(21, 4))

    def test_duplicate_json_keys_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'artifact.json'; path.write_text('{"rows":[],"rows":[]}')
            with self.assertRaises(ValueError): load_artifact(path)


class ModelTests(unittest.TestCase):
    def run_models(self, rows, artifact=None):
        return run_models(rows, artifact=artifact, rating_position=10, catalog_revision='synthetic-catalog-v1')

    def test_missing_cohort_exact_fallback_and_no_mutation(self):
        rows = model_rows(); before = copy.deepcopy(rows)
        results = self.run_models(rows)
        for result in results.values(): self.assertEqual(result, before)
        results['M1'][0]['title'] = 'changed'
        self.assertEqual(rows, before); self.assertEqual(results['M0'], before)

    def test_m0_frozen_m2_reranks_m3_keeps_formal_goal(self):
        rows = model_rows(); before = copy.deepcopy(rows)
        result = self.run_models(rows, parse_artifact(aggregate()))
        self.assertEqual(result['M0'], before); self.assertEqual(rows, before)
        self.assertEqual([r['song_id'] for r in result['M2']], [22, 23, 21])
        self.assertEqual(result['M3'][0]['target_score'], 1000000)
        self.assertEqual(result['M3'][0]['practice_target_score'], 950000)

    def test_unmatched_rows_keep_position_and_all_fields(self):
        rows = model_rows(); rows.insert(1, dict(rows[0], song_id=999))
        results = self.run_models(rows, parse_artifact(aggregate()))
        for result in results.values(): self.assertEqual(result[1], rows[1])

    def test_duplicate_candidate_identity_is_not_calibrated(self):
        rows = model_rows(); rows.append(copy.deepcopy(rows[0]))
        results = self.run_models(rows, parse_artifact(aggregate()))
        for result in results.values():
            self.assertEqual(result[0], rows[0]); self.assertEqual(result[3], rows[3])

    def test_crowns_and_completed_targets_are_not_reinterpreted(self):
        for key, target, pb in [('full_combo', None, 800000), ('dondaful', None, 800000),
                                 ('ziya', 920000, 960000), ('ziya', 1000000, 970000)]:
            rows = [dict(model_rows()[0], target_key=key, target_score=target, score=pb)]
            results = self.run_models(rows, parse_artifact(aggregate()))
            self.assertNotIn('practice_target_score', results['M3'][0])
