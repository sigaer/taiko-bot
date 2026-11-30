from copy import deepcopy
from datetime import datetime, timezone
import unittest

from taiko_bot.recommendation_pilot.local_cohort_r172 import LocalCohortIndex
from taiko_bot.recommendation_pilot.local_evidence_r172 import (
    AGENT_SOURCE, LOCAL_SOURCE, build_evidence_map, local_evidence, select_evidence,
)
from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)
CHART = 'song:1:course:4'


def authority(song=1):
    return dict(chartId=f'song:{song}:course:4', sourceSongId=song, difficulty=4,
                exists=True, chartRevision='catalog-new', sourceHash='catalog-hash',
                policies={'cn_current_playable': {'eligible':True}})


def aggregate(n=6):
    players = [dict(accountId=f'synthetic-{i}', rating=10.,
                    charts=[dict(canonicalChartId=CHART, score=850000+i*10000)]) for i in range(n)]
    return LocalCohortIndex(players).query(CHART, owner_id='synthetic-owner', rating_center=10.,
                                         pb=840000, target=910000)


def agent():
    return dict(status='available', grade='Limited',
        allowedUses=dict(ranking=True, targetCalibration=True, targetContext=True),
        distribution=dict(canonicalChartId=CHART, q25=700000, q50=800000, q75=900000,
                          distinctPlayerCount=100, effectiveSampleSize=80),
        provenance=dict(chartRevision='agent-old'))


def candidate(**values):
    row = dict(song_id=1, level=4, score=840000, target_score=910000, target_key='score',
               is_in_strict_range=True, is_unplayed=False)
    row.update(values)
    return row


class LocalEvidenceR172Tests(unittest.TestCase):
    def test_missing_agent_recovered_and_real_model_contract_used(self):
        local = local_evidence(aggregate(), authority(), catalog_revision='synthetic')
        selected = select_evidence(local)
        source = [candidate()]
        original = deepcopy(source)
        result = run_models_r16(source, evidence_by_chart={CHART:selected}, as_of=NOW)
        self.assertEqual(result['models']['M0'], original)
        self.assertEqual(source, original)
        self.assertEqual(selected['sourceSelection']['selectedSource'], LOCAL_SOURCE)
        for model in ('M1', 'M2', 'M3'):
            self.assertEqual(result['audit'][model]['participatingCharts'], [CHART])
            self.assertEqual(result['models'][model][0]['target_score'], 910000)
            self.assertEqual(result['audit'][model]['targetsChanged'], 0)
            self.assertEqual(result['audit'][model]['priority'], [])
            context = result['models'][model][0]['targetContextR16']
            self.assertEqual(context['personalAssessment'], 'unknown')
            self.assertIsNone(context['successProbability'])

    def test_local_preferred_without_pooling_or_mutating(self):
        local, exported = local_evidence(aggregate(), authority()), agent()
        before = deepcopy((local, exported))
        selected = select_evidence(local, exported)
        self.assertEqual(selected['distribution']['distinctPlayerCount'], 6)
        self.assertEqual(selected['distribution']['q50'], local['distribution']['q50'])
        self.assertEqual(selected['sourceComparison'][AGENT_SOURCE]['distribution']['distinctPlayerCount'], 100)
        self.assertFalse(selected['sourceSelection']['sourcesMerged'])
        self.assertEqual((local, exported), before)

    def test_small_local_sample_descriptive_and_agent_fallback_separate(self):
        local = local_evidence(aggregate(3), authority())
        self.assertEqual(local['status'], 'descriptive_only')
        self.assertTrue(local['allowedUses']['descriptive'])
        self.assertFalse(local['allowedUses']['ranking'])
        selected = select_evidence(local, agent())
        self.assertEqual(selected['sourceSelection']['selectedSource'], AGENT_SOURCE)
        self.assertEqual(selected['distribution']['distinctPlayerCount'], 100)
        self.assertEqual(selected['sourceComparison'][LOCAL_SOURCE]['distribution']['distinctPlayerCount'], 3)
        without = select_evidence(local)
        result = run_models_r16([candidate()], evidence_by_chart={CHART:without}, as_of=NOW)
        self.assertEqual(result['audit']['M1']['participatingCharts'], [])

    def test_overall_population_never_substitutes_for_missing_rating_condition(self):
        raw = aggregate()
        raw['conditioned'].update(status='unavailable', distinctPlayerCount=0, effectiveSampleSize=0,
                                  q25=None, q50=None, q75=None)
        local = local_evidence(raw, authority())
        self.assertEqual(local['status'], 'descriptive_only')
        self.assertIsNone(local['distribution'])
        self.assertEqual(local['overallDistribution']['distinctPlayerCount'], 6)
        self.assertEqual(select_evidence(local, agent())['sourceSelection']['selectedSource'], AGENT_SOURCE)

    def test_revision_differences_are_provenance_not_gate(self):
        local = local_evidence(aggregate(), authority(), provenance={
            'snapshotRevision':'captured-snapshots', 'sourceRevision':'local-reader-v1',
            'asOf':'2026-11-30T04:00:00Z', 'accountId':'never-export-this'})
        self.assertEqual(local['status'], 'available')
        selected = select_evidence(local, agent())
        self.assertEqual(selected['distribution']['snapshotRevision'], 'captured-snapshots')
        self.assertFalse(selected['provenance']['revisionEqualityRequired'])
        self.assertNotIn('accountId', selected['provenance'])
        self.assertEqual(selected['sourceComparison'][AGENT_SOURCE]['provenance']['chartRevision'], 'agent-old')

    def test_bad_chart_identity_or_unavailable_catalog_is_local_failure(self):
        for key, value in (('chartId','song:2:course:4'), ('sourceSongId',2), ('difficulty',5), ('exists',False)):
            entry = authority(); entry[key] = value
            local = local_evidence(aggregate(), entry)
            self.assertEqual(local['status'], 'unavailable')
            self.assertEqual(local['reasonCodes'], ['canonical_catalog_binding_unavailable'])
        entry = authority(); entry['policies']['cn_current_playable']['eligible'] = False
        self.assertEqual(local_evidence(aggregate(), entry)['status'], 'unavailable')

    def test_invalid_statistics_do_not_enter_models(self):
        for values in (dict(q25=1000000), dict(effectiveSampleSize=99), dict(q50=float('nan')),
                       dict(distinctPlayerCount=True)):
            raw = aggregate(); raw['conditioned'].update(values)
            evidence = local_evidence(raw, authority())
            self.assertFalse(evidence['allowedUses']['ranking'])
            self.assertIsNone(evidence['distribution'])

    def test_missing_owner_exclusion_or_rating_contract_refused(self):
        for key, value in (('ownerExcluded',False), ('ratingDefinition','old-Agent'),
                           ('ratingCenter',None), ('bandwidth',0)):
            raw = aggregate(); raw[key] = value
            self.assertEqual(local_evidence(raw, authority())['status'], 'unavailable')

    def test_explicit_chart_inclusive_and_optional_leave_out_preserved(self):
        raw = aggregate()
        raw['leaveChartOutSensitivity'] = dict(status='available', ratingCenter=9.9,
                                               distribution=deepcopy(raw['conditioned']))
        evidence = local_evidence(raw, authority())
        self.assertIn('included', evidence['provenance']['targetChartInPrimaryRating'])
        self.assertEqual(evidence['leaveChartOutSensitivity'], raw['leaveChartOutSensitivity'])
        self.assertEqual(evidence['distribution']['ratingCenter'], 10.)
        self.assertEqual(evidence['grade'], 'Limited')
        self.assertIsNone(evidence['distribution']['confidenceInterval'])

    def test_crown_distribution_does_not_grant_ready_or_score_context(self):
        selected = select_evidence(local_evidence(aggregate(), authority()))
        result = run_models_r16([candidate(target_key='full_combo')],
                               evidence_by_chart={CHART:selected}, as_of=NOW)
        for use in ('personalPrediction','readyNow','crownAssessment'):
            self.assertFalse(selected['allowedUses'][use])
        for model in ('M1','M2','M3'):
            self.assertEqual(result['audit'][model]['participatingCharts'], [])
            self.assertEqual(result['audit'][model]['priority'], [])

    def test_build_map_recovers_new_chart_and_preserves_agent_only_chart(self):
        exported = agent()
        exported['distribution']['canonicalChartId'] = 'song:2:course:4'
        catalog = dict(catalogRevision='synthetic', charts={'1:4':authority(), '2:4':authority(2)})
        references = build_evidence_map({CHART:aggregate()}, catalog,
                                        {'song:2:course:4':exported})
        self.assertEqual(references[CHART]['sourceSelection']['selectedSource'], LOCAL_SOURCE)
        self.assertEqual(references['song:2:course:4']['sourceSelection']['selectedSource'], AGENT_SOURCE)

    def test_ess_below_threshold_is_descriptive_even_with_many_players(self):
        raw = aggregate(20)
        raw['conditioned']['effectiveSampleSize'] = 2.5
        evidence = local_evidence(raw, authority())
        self.assertEqual(evidence['status'], 'descriptive_only')
        self.assertFalse(evidence['allowedUses']['ranking'])


if __name__ == '__main__':
    unittest.main()
