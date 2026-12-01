from copy import deepcopy
import unittest

from test_agent_handoff import native, package
from taiko_bot.recommendation_pilot.agent_intake_r15 import (
    REVIEWED_SOURCE_MANIFEST, load_agent_package_r15,
)
from taiko_bot.recommendation_pilot.agent_cohort import load_agent_package
from taiko_bot.recommendation_pilot.cohort_query_r15 import evaluate_native, rating_query


class AgentIntakeR15Tests(unittest.TestCase):
    def data(self):
        data = native(); data['sourceManifest'] = REVIEWED_SOURCE_MANIFEST
        return data

    def test_unchanged_valid_package_matches_original_snapshot(self):
        raw = package(self.data())
        intake = load_agent_package_r15(raw)
        self.assertEqual(intake.snapshot, load_agent_package(raw))
        self.assertEqual(intake.report['quarantinedChartCount'], 0)
        self.assertIsNotNone(intake.semantics)

    def test_malformed_chart_does_not_close_valid_chart(self):
        data = self.data()
        for key, updates in [('22:4', {'q25_score': 999999}),
                             ('23:4', {'n': -1}), ('24:4', {'effective_sample_size': 0}),
                             ('25:4', {'effective_sample_size': float('nan')})]:
            data['charts'][key] = dict(data['charts']['21:4'], **updates)
        data['charts']['wrong-key'] = deepcopy(data['charts']['21:4'])
        intake = load_agent_package_r15(package(data))
        self.assertEqual(intake.report['validChartCount'], 1)
        self.assertEqual(intake.report['quarantinedChartCount'], 5)
        mapping = dict(agentChartKey='21:4', canonicalChartId='song:21:course:4',
                       catalogIdentityStatus='verified')
        result = evaluate_native(intake.snapshot, mapping, rating_query(10, intake.snapshot),
                                 semantics=intake.semantics)
        self.assertEqual(result['status'], 'available')
        self.assertTrue(result['allowedUses']['ranking'])

    def test_package_tamper_or_wrong_shared_score_semantics_still_rejected(self):
        with self.assertRaises(ValueError):
            load_agent_package_r15(package(self.data(), tamper=True))
        data = self.data(); data['units'] = 'precision'
        with self.assertRaises(ValueError):
            load_agent_package_r15(package(data))
        with self.assertRaises(ValueError):
            load_agent_package_r15(package(self.data(), extra=True))

    def test_unreviewed_source_not_silently_given_reviewed_contract(self):
        intake = load_agent_package_r15(package(native()))
        self.assertEqual(len(intake.snapshot.charts), 1)
        self.assertIsNone(intake.semantics)

    def test_equal_opaque_hash_does_not_override_distinct_logical_keys(self):
        data = self.data(); data['charts']['22:4'] = deepcopy(data['charts']['21:4'])
        intake = load_agent_package_r15(package(data))
        self.assertEqual(intake.report['validChartCount'], 2)
        self.assertEqual([c.song_id for c in intake.snapshot.charts], [21, 22])
