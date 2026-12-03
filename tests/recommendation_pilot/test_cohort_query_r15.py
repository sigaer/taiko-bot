from copy import deepcopy
from dataclasses import replace
import unittest

from test_cohort_query_r14 import fixture
from taiko_bot.recommendation_pilot.cohort_query_r14 import NativeSemantics, snapshot_fingerprint
from taiko_bot.recommendation_pilot.cohort_query_r15 import (
    evaluate_native, logical_mapping, rating_query,
)


def context():
    snapshot, old, _, semantics = fixture()
    old.update(catalogIdentityStatus='verified', agentSongId=21, agentCourse=4)
    mapped = logical_mapping(snapshot, r14_mapping={'charts': {'21:4': old}})['charts']['21:4']
    return snapshot, mapped, rating_query(10.4, snapshot), semantics


class CohortQueryR15Tests(unittest.TestCase):
    def query(self, args=None, **kw):
        snapshot, mapping, rating, semantics = args or context()
        return evaluate_native(snapshot, mapping, rating, semantics=semantics, **kw)

    def test_revision_mismatch_is_provenance_not_rejection(self):
        args = context()
        args[1].update(revisionStatus='unavailable', scoreStatus='mismatch',
                       chartRevision='different-revision', sourceHash=None)
        result = self.query(args, pb=880000, target_score=970000)
        self.assertEqual(result['grade'], 'Limited')
        self.assertTrue(result['allowedUses']['ranking'])
        self.assertEqual(result['provenance']['chartRevision'], 'different-revision')
        self.assertEqual(result['provenance']['agentChartRevision'], 'd'*64)
        self.assertFalse(result['provenance']['revisionEqualityRequired'])
        self.assertEqual(result['currentPosition']['band'], 'q25_to_q50')
        self.assertEqual(result['targetPosition']['band'], 'above_q75')

    def test_invalid_logical_identity_is_local(self):
        for field, value in [('catalogIdentityStatus', 'unavailable'),
                             ('canonicalChartId', 'song:21:course:5')]:
            args = context(); args[1][field] = value
            self.assertEqual(self.query(args)['status'], 'unavailable')

    def test_current_authority_overrides_old_catalog_binding(self):
        snapshot, old, _, _ = context()
        entry = dict(chartId='song:21:course:4', sourceSongId=21, difficulty=4,
                     exists=True, policies={'cn_current_playable': {'eligible': False}})
        authority = dict(catalogRevision='new', charts={'21:4': entry})
        result = logical_mapping(snapshot, authority, r14_mapping={'charts': {'21:4': old}})
        self.assertEqual(result['coverage']['logicalIdentityMapped'], 0)
        entry['policies']['cn_current_playable']['eligible'] = True
        result = logical_mapping(snapshot, authority)
        self.assertEqual(result['coverage']['logicalIdentityMapped'], 1)
        self.assertIsNone(result['charts']['21:4']['sourceHash'])

    def test_single_center_distance_does_not_invent_reweighting(self):
        snapshot, mapping, _, semantics = context()
        query = rating_query(14.0, snapshot)
        result = self.query((snapshot, mapping, query, semantics))
        self.assertEqual(query['ratingDistance'], 4)
        self.assertFalse(query['withinSourceBandwidth'])
        self.assertEqual(query['availableCenterCount'], 1)
        self.assertTrue(result['allowedUses']['ranking'])
        self.assertEqual(result['distribution']['q50'], 900000)
        self.assertFalse(result['distribution']['quantilesReweightedForQuery'])
        self.assertFalse(result['distribution']['ratingMappingEstimated'])

    def test_multiple_centers_choose_actual_nearest_deterministically(self):
        snapshot = context()[0]
        other = replace(snapshot, rating_center=12, sha256='f'*64)
        query = rating_query(11.6, [snapshot, other])
        self.assertEqual(query['agentRatingCenter'], 12)
        self.assertEqual(query['availableCenterCount'], 2)
        self.assertFalse(query['estimated'])
        self.assertEqual(rating_query(11, [other, snapshot])['agentRatingCenter'], 10)

    def test_small_sample_valid_reference_not_confidence_or_personal_prediction(self):
        snapshot, mapping, _, _ = context()
        snapshot = replace(snapshot, charts=(replace(snapshot.charts[0],
            distinct_player_count=2, effective_sample_size=1.1),))
        semantics = NativeSemantics(snapshot.sha256, snapshot_fingerprint(snapshot),
                                   snapshot.source_manifest, ('synthetic-only',))
        result = self.query((snapshot, mapping, rating_query(10, snapshot), semantics))
        self.assertTrue(result['allowedUses']['ranking'])
        self.assertIn('small_sample_reference', result['reasonCodes'])
        self.assertFalse(result['allowedUses']['personalPrediction'])
        self.assertFalse(result['allowedUses']['readyNow'])
        for field in ('confidenceInterval', 'ratingCoverage', 'FC', 'DF', 'Clear'):
            self.assertIsNone(result['distribution'][field])

    def test_bad_chart_statistics_only_reject_queried_row(self):
        snapshot, mapping, _, _ = context()
        bad = replace(snapshot.charts[0], song_id=22, q25=1000000)
        snapshot = replace(snapshot, charts=snapshot.charts + (bad,))
        semantics = NativeSemantics(snapshot.sha256, snapshot_fingerprint(snapshot),
                                   snapshot.source_manifest, ('synthetic-only',))
        query = rating_query(10, snapshot)
        self.assertEqual(self.query((snapshot, mapping, query, semantics))['status'], 'available')
        bad_mapping = dict(mapping, agentChartKey='22:4', canonicalChartId='song:22:course:4')
        self.assertIn('invalid_chart_statistics',
            self.query((snapshot, bad_mapping, query, semantics))['reasonCodes'])

    def test_unavailable_rating_keeps_descriptive_distribution(self):
        snapshot, mapping, _, semantics = context()
        query = rating_query(None, snapshot)
        result = self.query((snapshot, mapping, query, semantics))
        self.assertTrue(result['allowedUses']['descriptive'])
        self.assertFalse(result['allowedUses']['ranking'])
        for value in (None, -1, True, float('nan')):
            self.assertFalse(rating_query(value, snapshot)['queryEligible'])

    def test_missing_pb_is_unknown_and_asof_not_assigned_timezone(self):
        args = context(); before = deepcopy(args)
        result = self.query(args)
        self.assertEqual(result['currentPosition']['status'], 'unavailable')
        self.assertEqual(result['distribution']['asOf'], args[0].as_of)
        self.assertIsNone(result['distribution']['ratingCoverage'])
        self.assertEqual(args, before)

    def test_content_binding_preserved(self):
        snapshot, mapping, rating, semantics = context()
        changed = replace(snapshot, charts=(replace(snapshot.charts[0], q50=920000),))
        self.assertIn('source_semantics_content_mismatch',
                      self.query((changed, mapping, rating, semantics))['reasonCodes'])
