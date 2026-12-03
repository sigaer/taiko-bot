from copy import deepcopy
from datetime import datetime, timezone
import unittest

from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from taiko_bot.recommendation_pilot.cohort_models_r15 import run_models_r15
from test_actionability_r11 import score_fixture

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def row(song, **kwargs):
    return dict(song_id=song, level=4, score=700000, target_score=950000,
                target_key='score', is_in_strict_range=True, is_unplayed=False, **kwargs)


def ref(song, **kwargs):
    distribution = dict(canonicalChartId=f'song:{song}:course:4', q25=750000,
                        q50=800000, q75=900000, ratingDistance=.095)
    distribution.update(kwargs)
    return dict(status='available', allowedUses={'ranking':True, 'targetCalibration':True},
                distribution=distribution)


class CohortModelsR15Tests(unittest.TestCase):
    def test_full_pool_rank_before_display_and_frozen_baselines(self):
        base = [row(i) for i in range(1, 21)]
        pool = base + [dict(row(21), target_score=850000)]
        r13 = [dict(r, adaptive={'role':'retained'}) for r in base]
        refs = {f'song:{i}:course:4':ref(i) for i in range(1,22)}
        before = deepcopy((base, pool, r13, refs))
        result = run_models_r15(base, candidate_pool=pool, r13_rows=r13,
                                evidence_by_chart=refs, as_of=NOW)
        self.assertEqual(result['models']['M0'], base)
        self.assertEqual(result['models']['R13'], r13)
        self.assertEqual(result['models']['M1'][0]['song_id'],21)
        self.assertEqual(len(result['models']['M1']),20)
        self.assertEqual(len(result['evaluatedModels']['M1']),21)
        audit = result['audit']['M1']
        self.assertEqual(len(audit['participatingCharts']),21)
        self.assertEqual(len(audit['selectedParticipatingCharts']),20)
        self.assertEqual(audit['addedSelectedCharts'],['song:21:course:4'])
        self.assertEqual((base,pool,r13,refs),before)

    def test_unknown_slots_and_strict_unplayed_scopes_preserved(self):
        rows = [row(1), row(2), dict(row(3),target_score=850000),
                dict(row(4),is_in_strict_range=False,target_score=850000),
                dict(row(5),is_unplayed=True,score=0,target_score=850000)]
        refs = {f'song:{i}:course:4':ref(i) for i in (1,3,4,5)}
        result = run_models_r15(rows,evidence_by_chart=refs,as_of=NOW)
        self.assertEqual([r['song_id'] for r in result['models']['M1']],[3,2,1,4,5])
        self.assertEqual(result['models']['M1'][1],rows[1])
        self.assertEqual(result['audit']['M1']['nonCohortCharts'],['song:2:course:4'])
        self.assertEqual(result['models']['M1'][4]['cohortTargetAssessment']['currentPosition']['band'],'unknown')

    def test_pb_position_breaks_target_ties_without_personal_prediction(self):
        rows = [dict(row(1),score=850000), dict(row(2),score=710000)]
        result=run_models_r15(rows,evidence_by_chart={f'song:{i}:course:4':ref(i) for i in (1,2)},as_of=NOW)
        self.assertEqual([r['song_id'] for r in result['models']['M1']],[2,1])
        assessment=result['models']['M1'][0]['cohortTargetAssessment']
        self.assertEqual(assessment['personalReachability'],'unknown')
        self.assertIsNone(assessment['successProbability'])
        self.assertEqual(result['audit']['M1']['priority'],[])

    def test_target_context_full_pool_no_numeric_change_or_fake_participation(self):
        base=[row(1)]
        pool=[row(2),dict(row(3),score=None,target_score=None)]
        refs={f'song:{i}:course:4':ref(i) for i in range(1,4)}
        result=run_models_r15(base,candidate_pool=pool,evidence_by_chart=refs,as_of=NOW,limit=1)
        audit=result['audit']['M2']
        self.assertEqual(len(audit['evidenceConsultedCharts']),3)
        self.assertEqual(len(audit['participatingCharts']),2)
        self.assertEqual(len(audit['selectedParticipatingCharts']),1)
        self.assertEqual(audit['targetsChanged'],0)
        self.assertEqual(audit['rankChanged'],0)
        for actual,expected in zip(result['evaluatedModels']['M2'],base+pool):
            self.assertEqual(actual['target_score'],expected['target_score'])
            self.assertNotIn('cohortPracticeTarget',actual)

    def test_duplicate_completed_and_crown_handling_are_local(self):
        base=[dict(row(1),score=950000),dict(row(2),target_key='full_combo',score=999999),row(3)]
        pool=[row(3),row(4)]
        result=run_models_r15(base,candidate_pool=pool,
             evidence_by_chart={f'song:{i}:course:4':ref(i) for i in range(1,5)},as_of=NOW)
        self.assertEqual(result['models']['M0'],base)
        self.assertEqual([r['song_id'] for r in result['models']['M1']],[2,3,4])
        self.assertNotIn('cohortR15',result['models']['M1'][0])
        self.assertEqual(result['audit']['M1']['duplicateCharts'],['song:3:course:4'])
        self.assertEqual(result['audit']['M1']['removed'][0]['reason'],'TARGET_ALREADY_ACHIEVED')

    def test_hybrid_preserves_r13_veto_and_deprioritization(self):
        base=[row(1),row(2),dict(row(3),target_score=850000)]
        r13=[row(2),dict(base[2],refinement={'decision':{'priority':'deprioritized'}})]
        pool=base+[row(4)]
        result=run_models_r15(base,candidate_pool=pool,r13_rows=r13,
            technical_by_chart={'song:4:course:4':{'prerequisites':{'status':'blocked'}}},
            evidence_by_chart={f'song:{i}:course:4':ref(i) for i in range(1,5)},as_of=NOW)
        self.assertEqual([r['song_id'] for r in result['models']['M3']],[2,3])
        self.assertEqual(result['models']['R13'],r13)
        self.assertEqual({x['reason'] for x in result['audit']['M3']['removed']},
                         {'R13_ORIGINAL_VETO','EXPLICIT_TECHNICAL_VETO'})

    def test_unavailable_cohort_keeps_independent_candidate_evidence(self):
        base=[row(1)]; pool=[row(2)]
        result=run_models_r15(base,candidate_pool=pool,as_of=NOW)
        self.assertEqual(result['models']['M1'][0],base[0])
        self.assertEqual([r['song_id'] for r in result['models']['M1']],[1,2])
        self.assertEqual(result['models']['M3'][1]['cohortDiscoveryR15']['role'],'ordinary_reference')
        self.assertEqual(result['models']['M3'][1]['cohortDiscoveryR15']['technicalEvidence'],'unknown')
        self.assertEqual(result['audit']['M3']['priority'],[])

    def test_existing_b4_gate_is_unchanged_and_does_not_fill_with_stretch(self):
        action,evidence,now=score_fixture()
        rows=[]
        for song,score_target in ((1,920000),(2,970000),(3,970000)):
            a=deepcopy(action); e=deepcopy(evidence)
            chart=f'song:{song}:course:4'
            a.update(canonicalChartId=chart,target_score=score_target)
            a['targetHash']=target_hash(a)
            e['scope']['canonicalChartId']=chart;e['prediction']['canonicalChartId']=chart
            rows.append(dict(row(song),score=900000,target_score=score_target,action=a,
                actionability=evaluate(a,e,as_of=now),familyId=f'synthetic:{song}'))
        result=run_models_r15(rows,as_of=now)
        priorities=result['audit']['M3']['priority']
        ready=sum(r['actionability']['readiness']=='ready_now' for r in priorities)
        self.assertGreaterEqual(ready*2,len(priorities))
        self.assertEqual(len(priorities),2)

    def test_nonempty_unknown_training_is_not_available_training_evidence(self):
        result=run_models_r15([row(1)], candidate_pool=[row(2)],
            technical_by_chart={'song:2:course:4':{k:{'status':'unknown'} for k in
                ('skillStimulus','technicalRelevance','difficultyFit','prerequisites')}}, as_of=NOW)
        candidate=result['models']['M3'][1]
        self.assertEqual(candidate['cohortDiscoveryR15']['technicalEvidence'],'unknown')
        self.assertFalse(candidate['cohortDiscoveryR15']['independentTrainingReplacement'])
        self.assertEqual(result['audit']['M3']['priority'],[])

    def test_uncharted_record_is_local_and_display_zero_is_valid(self):
        result=run_models_r15([row(1)],candidate_pool=[{'song_id':'bad','level':4}],as_of=NOW,limit=0)
        self.assertEqual(result['models']['M1'],[])
        self.assertEqual(result['audit']['M1']['invalidIdentityCount'],1)
        self.assertEqual(len(result['evaluatedModels']['M1']),1)
