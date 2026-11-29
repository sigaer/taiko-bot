from copy import deepcopy
from dataclasses import replace
import unittest

from fixtures import aggregate, model_rows
from test_agent_handoff import native
from taiko_bot.recommendation_pilot.agent_cohort import parse_agent_artifact
from taiko_bot.recommendation_pilot.cohort import parse_artifact, RATING_DEFINITION, SCORE_DEFINITION
from taiko_bot.recommendation_pilot.optimization import Binding
from taiko_bot.recommendation_pilot.cohort_evidence_r12 import (
    CohortContract, artifact_fingerprint, evaluate_cohort,
)


def verified_fixture():
    artifact = parse_artifact(aggregate())
    row = dict(model_rows()[0], canonicalChartId='synthetic:21:4',
               chartRevision='synthetic-chart-r1', sourceHash='synthetic-source')
    binding = Binding(row['canonicalChartId'], artifact.catalog_revision, 'synthetic-r1',
                      row['chartRevision'], row['sourceHash'], RATING_DEFINITION,
                      SCORE_DEFINITION, 'synthetic-contract-review')
    contract = CohortContract(artifact_fingerprint(artifact), binding.canonical_chart_id,
        binding.catalog_revision, binding.chart_revision, binding.source_hash,
        binding.snapshot_revision, RATING_DEFINITION, SCORE_DEFINITION,
        'distinct-player-chart-personal-best', 'one-personal-best-per-distinct-player-chart',
        'absent-is-unknown-excluded-not-zero', 'explicit-rating-interval',
        'observed-distinct-players/eligible-matched-distinct-players',
        '2026-10-01T00:00:00+08:00', '2026-11-20T00:00:00+08:00',
        '2026-11-21T00:00:00+08:00', '2026-12-01T00:00:00+08:00',
        binding.verification_ref, 'synthetic-formula-v1', 'synthetic-PB-source-v1')
    return row, dict(artifact=artifact, binding=binding, contract=contract,
                    rating_position=10, catalog_revision=artifact.catalog_revision,
                    as_of='2026-11-29T00:00:00+08:00')


class CohortEvidenceR12Tests(unittest.TestCase):
    def test_verified_reference_is_not_reachability_or_inverse_probability(self):
        row, args = verified_fixture()
        before = deepcopy(row)
        actual = evaluate_cohort(row, **args)
        self.assertEqual(actual['status'], 'available')
        self.assertEqual(actual['currentPosition']['band'], 'below_q25')
        self.assertEqual(actual['targetPosition']['band'], 'above_q75')
        self.assertIsNone(actual['targetPosition']['percentile'])
        self.assertIsNone(actual['targetPosition']['successProbability'])
        self.assertEqual(actual['inverse']['status'], 'unavailable')
        self.assertEqual(actual['evidence']['targetAssessment'], 'not_determined_by_cohort_alone')
        self.assertEqual(row, before)

    def test_chart_revision_source_catalog_and_snapshot_must_match(self):
        for field in ('canonical_chart_id', 'catalog_revision', 'chart_revision',
                      'source_hash', 'snapshot_revision', 'rating_definition', 'score_definition'):
            row, args = verified_fixture()
            args['binding'] = replace(args['binding'], **{field: 'different'})
            with self.subTest(field=field):
                self.assertEqual(evaluate_cohort(row, **args)['status'], 'unavailable')

    def test_changed_aggregate_requires_new_content_bound_review(self):
        row, args = verified_fixture()
        args['artifact'] = replace(args['artifact'], rows=(
            replace(args['artifact'].rows[0], q75=960000), *args['artifact'].rows[1:]))
        self.assertIn('aggregate_content_mismatch', evaluate_cohort(row, **args)['reasonCodes'])

    def test_low_coverage_small_samples_and_wide_uncertainty_do_not_surface_quantiles(self):
        for changes in ({'coverage': .49}, {'effective_sample_size': 19},
                        {'distinct_player_count': 29, 'effective_sample_size': 20},
                        {'median_ci': (800000, 1000001)}, {'q75': 1050001}):
            row, args = verified_fixture()
            args['artifact'] = replace(args['artifact'], rows=(
                replace(args['artifact'].rows[0], **changes), *args['artifact'].rows[1:]))
            args['contract'] = replace(args['contract'], artifact_fingerprint=artifact_fingerprint(args['artifact']))
            result = evaluate_cohort(row, **args)
            with self.subTest(changes=changes):
                self.assertEqual(result['status'], 'unavailable')
                self.assertIsNone(result['distribution'])

    def test_missing_score_never_becomes_zero_or_unplayed_assumption(self):
        row, args = verified_fixture()
        for value in (None, True, float('nan'), -1):
            result = evaluate_cohort(dict(row, score=value), **args)
            self.assertEqual(result['status'], 'available')
            self.assertEqual(result['currentPosition']['status'], 'unavailable')
        self.assertEqual(evaluate_cohort(dict(row, score=0), **args)['currentPosition']['band'], 'below_q25')

    def test_missing_semantics_timezone_and_expired_evidence_abstain(self):
        for field, value in (('observation_unit', 'plays'), ('duplicate_policy', ''),
                             ('missing_policy', 'missing-is-zero'), ('coverage_definition', ''),
                             ('rating_match', 'kernel'), ('rating_formula_ref', ''),
                             ('source_semantics_ref', ''), ('published_at', '2026-11-21'),
                             ('valid_until', '2026-11-22T00:00:00+08:00')):
            row, args = verified_fixture()
            args['contract'] = replace(args['contract'], **{field: value})
            with self.subTest(field=field):
                self.assertEqual(evaluate_cohort(row, **args)['status'], 'unavailable')

    def test_native_kernel_cannot_be_promoted_with_a_contract_or_inverse_guess(self):
        row, args = verified_fixture()
        args['artifact'] = parse_agent_artifact(native())
        result = evaluate_cohort(row, **args)
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('matched_pool_coverage_missing', result['reasonCodes'])
        self.assertIsNone(result['distribution'])
        self.assertEqual(result['inverse']['status'], 'unavailable')

    def test_ambiguous_identity_and_rating_interval_boundaries_fail_closed(self):
        row, args = verified_fixture()
        self.assertEqual(evaluate_cohort(row, **dict(args, rating_position=12))['status'], 'unavailable')
        self.assertEqual(evaluate_cohort(row, **dict(args, rating_position=8))['status'], 'available')
        args['artifact'] = replace(args['artifact'], identities=args['artifact'].identities * 2)
        self.assertIn('chart_identity_unverified', evaluate_cohort(row, **args)['reasonCodes'])
