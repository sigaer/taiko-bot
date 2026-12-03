from copy import deepcopy
from dataclasses import replace
import unittest

from test_agent_handoff import native, package
from taiko_bot.recommendation_pilot.agent_cohort import load_agent_package
from taiko_bot.recommendation_pilot.cohort_query_r14 import (
    NativeSemantics, evaluate_native, release_semantics, snapshot_fingerprint,
)


def fixture(data=None):
    snapshot = load_agent_package(package(data or native()))
    chart = snapshot.charts[0]
    mapping = dict(agentChartKey='21:4', agentChartIdentity=chart.chart_identity,
        agentChartRevision=chart.chart_revision, canonicalChartId='song:21:course:4',
        catalogRevision='synthetic-catalog', chartRevision='synthetic-revision',
        sourceHash='e'*64, identityStatus='verified', revisionStatus='verified',
        scoreStatus='verified')
    rating = dict(status='exact', queryEligible=True, artifactSha256=snapshot.sha256,
                  agentRatingCenter=snapshot.rating_center, bandwidth=1.0)
    semantics = NativeSemantics(snapshot.sha256, snapshot_fingerprint(snapshot),
                               snapshot.source_manifest, ('synthetic-source-only',))
    return snapshot, mapping, rating, semantics


class NativeQueryR14Tests(unittest.TestCase):
    def query(self, args, **kw):
        snapshot, chart, rating, semantics = args
        return evaluate_native(snapshot, chart, rating, semantics=semantics, **kw)

    def test_missing_optional_metadata_retains_limited_score_reference(self):
        result = self.query(fixture(), pb=880000, target_score=970000)
        self.assertEqual((result['status'], result['grade']), ('available', 'Limited'))
        self.assertTrue(result['allowedUses']['ranking'])
        self.assertTrue(result['allowedUses']['targetCalibration'])
        self.assertFalse(result['allowedUses']['readyNow'])
        for field in ('confidenceInterval', 'ratingCoverage', 'FC', 'DF', 'Clear'):
            self.assertIsNone(result['distribution'][field])
        self.assertEqual(result['distribution']['iqr'], 100000)
        self.assertEqual(result['currentPosition']['band'], 'q25_to_q50')
        self.assertEqual(result['targetPosition']['band'], 'above_q75')
        self.assertIsNone(result['targetPosition']['successProbability'])

    def test_low_sample_or_wide_iqr_is_descriptive_only(self):
        for update in ({'n': 12, 'effective_sample_size': 8}, {'q75_score': 1100000}):
            data = native(); data['charts']['21:4'].update(update)
            result = self.query(fixture(data))
            self.assertEqual(result['status'], 'available')
            self.assertTrue(result['allowedUses']['descriptive'])
            self.assertFalse(result['allowedUses']['ranking'])
            self.assertFalse(result['allowedUses']['targetCalibration'])

    def test_insufficient_sample_is_chart_local(self):
        data = native()
        data['charts']['22:4'] = dict(data['charts']['21:4'], chartIdentity='f'*64,
                                    n=2, effective_sample_size=1.5)
        args = fixture(data)
        self.assertEqual(self.query(args)['status'], 'available')
        args[1].update(agentChartKey='22:4', agentChartIdentity='f'*64)
        self.assertEqual(self.query(args)['grade'], 'Insufficient')

    def test_independent_chart_identity_revision_and_score_gates(self):
        for field in ('identityStatus', 'revisionStatus', 'scoreStatus',
                      'agentChartIdentity', 'agentChartRevision', 'agentChartKey'):
            args = fixture(); args[1][field] = 'unavailable'
            with self.subTest(field=field):
                self.assertEqual(self.query(args)['status'], 'unavailable')

    def test_content_changed_without_reapproval_abstains(self):
        snapshot, mapping, rating, contract = fixture()
        changed = replace(snapshot, charts=(replace(snapshot.charts[0], q50=910000),))
        result = self.query((changed, mapping, rating, contract))
        self.assertIn('source_semantics_content_mismatch', result['reasonCodes'])

    def test_unknown_release_or_wrong_score_semantics_not_auto_promoted(self):
        args = fixture()
        self.assertIsNone(release_semantics(args[0]))
        self.assertEqual(evaluate_native(*args[:3])['status'], 'unavailable')
        wrong = (*args[:3], replace(args[3], observation_unit='play-session'))
        self.assertEqual(self.query(wrong)['status'], 'unavailable')

    def test_rating_query_must_be_bound_to_release_and_source_center(self):
        for field, value in (('agentRatingCenter', 10.1), ('bandwidth', 2.0),
                             ('queryEligible', False), ('artifactSha256', 'changed'),
                             ('status', 'interpolated')):
            args = fixture(); args[2][field] = value
            with self.subTest(field=field):
                result = self.query(args)
                self.assertEqual(result['status'], 'available')
                self.assertTrue(result['allowedUses']['descriptive'])
                self.assertFalse(result['allowedUses']['ranking'])
                self.assertFalse(result['allowedUses']['targetCalibration'])
        args = fixture(); args[2].clear()
        self.assertTrue(self.query(args)['allowedUses']['descriptive'])

    def test_nearby_reference_preserves_source_distribution_no_reweighting(self):
        args = fixture(); args[2]['status'] = 'nearby_source_reference'
        result = self.query(args)
        self.assertEqual(result['distribution']['ratingCenter'], 10.0)
        self.assertFalse(result['distribution']['quantilesReweightedForQuery'])
        self.assertIn('nearby_source_center_sensitivity_not_rematched_distribution', result['reasonCodes'])

    def test_estimated_coordinate_is_labelled_and_needs_bound_reproduction(self):
        args = fixture()
        args[2].update(version='bot-r1.4-rating-mapping/1', status='estimated_coordinate', estimated=True,
            formulaEquivalent=True, constantsEquivalent=False, queryMatched=False,
            legacyManifestVerified=True, legacyCenterReproduced=True,
            producerConstantsBindingVerified=False, legacyConfigSha256='a'*64,
            currentConfigSha256='b'*64, inputRecordsSha256='c'*64,
            legacyManifestSha256='d'*64,
            legacyQueryRating=10.0, botRating=10.095)
        result = self.query(args)
        self.assertTrue(result['allowedUses']['ranking'])
        self.assertTrue(result['allowedUses']['targetCalibration'])
        self.assertEqual(result['grade'], 'Limited')
        self.assertEqual(result['distribution']['dataKind'], 'observed-anonymous-aggregate')
        self.assertTrue(result['distribution']['ratingMappingEstimated'])
        self.assertFalse(result['distribution']['quantilesReweightedForQuery'])
        self.assertEqual(result['provenance']['ratingCoordinateEvidence']['legacyQueryRating'], 10)
        for field, value in (('legacyQueryRating', 10.01), ('legacyManifestVerified', False),
                             ('inputRecordsSha256', ''), ('estimated', False),
                             ('producerConstantsBindingVerified', True)):
            changed = deepcopy(args); changed[2][field] = value
            with self.subTest(field=field):
                actual = self.query(changed)
                self.assertTrue(actual['allowedUses']['descriptive'])
                self.assertFalse(actual['allowedUses']['ranking'])
                self.assertFalse(actual['allowedUses']['targetCalibration'])

    def test_missing_personal_score_is_not_zero_or_session(self):
        for pb in (None, True, float('nan'), -1):
            result = self.query(fixture(), pb=pb)
            self.assertEqual(result['currentPosition']['status'], 'unavailable')
        result = self.query(fixture(), pb=0)
        self.assertEqual(result['currentPosition']['band'], 'below_q25')
        self.assertEqual(result['provenance']['personalScoreMeaning'], 'personal-best-snapshot-not-play-session')

    def test_broad_account_count_never_becomes_chart_coverage(self):
        args = fixture(); before = deepcopy(args)
        result = self.query(args, as_of='2026-11-29T12:00:00+08:00')
        self.assertEqual(result['distribution']['asOf'], args[0].as_of)
        self.assertNotIn('+', result['distribution']['asOf'])
        self.assertIsNone(result['distribution']['ratingCoverage'])
        self.assertEqual(args, before)
