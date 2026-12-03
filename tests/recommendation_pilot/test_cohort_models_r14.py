from copy import deepcopy
import unittest
from taiko_bot.recommendation_pilot.cohort_models_r14 import run_cohort_models
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.actionability import target_hash
from test_actionability_r11 import score_fixture


def fixture():
    action,evidence,now=score_fixture()
    chart='song:1:course:4'
    action['canonicalChartId']=chart;action['targetHash']=target_hash(action)
    evidence['scope']['canonicalChartId']=chart;evidence['prediction']['canonicalChartId']=chart
    row=dict(song_id=1,level=4,title='Synthetic score',score=900000,target_score=950000,target_key='synthetic')
    ctx=dict(candidateSha256=digest(row),action=action,evidence=evidence,familyId='synthetic:1')
    ref=dict(status='available',grade='Limited',allowedUses={'ranking':True,'targetCalibration':True},
        distribution=dict(canonicalChartId=chart,q25=900000,q50=920000,q75=930000),
        provenance={k:action[k] for k in ('canonicalChartId','catalogRevision','chartRevision','sourceHash')})
    return row,ctx,ref,now


class CohortModelsTests(unittest.TestCase):
    def test_unavailable_preserves_m0_and_independent_r13(self):
        row,ctx,ref,now=fixture();original=deepcopy(row)
        result=run_cohort_models([row],r13_rows=[],as_of=now)
        self.assertEqual(result['models']['M0'],[row]);self.assertEqual(result['models']['M1'],[row])
        self.assertEqual(result['models']['M2'],[row]);self.assertEqual(result['models']['M3'],[])
        self.assertEqual(row,original)

    def test_ranking_only_moves_verified_positions_in_original_group(self):
        row,ctx,ref,now=fixture();other=dict(row,song_id=2,target_score=920000)
        unknown=dict(row,song_id=3);ref2=deepcopy(ref);ref2['distribution']['canonicalChartId']='song:2:course:4'
        result=run_cohort_models([row,unknown,other],evidence_by_chart={'song:1:course:4':ref,'song:2:course:4':ref2},as_of=now)
        self.assertEqual([r['song_id'] for r in result['models']['M1']],[2,3,1])
        self.assertEqual(result['models']['M1'][1],unknown)
        self.assertEqual(result['audit']['M1']['rankChanged'],2)
        self.assertEqual(result['audit']['M1']['priority'],[])

    def test_reference_does_not_invent_personal_target_or_probability(self):
        row,ctx,ref,now=fixture()
        result=run_cohort_models([row],evidence_by_chart={'song:1:course:4':ref},as_of=now)
        candidate=result['models']['M2'][0]
        self.assertNotIn('cohortPracticeTarget',candidate)
        self.assertEqual(candidate['target_score'],950000)
        self.assertIsNone(candidate['cohortTargetAssessment']['successProbability'])

    def test_optional_step_requires_independent_current_personal_evidence(self):
        row,ctx,ref,now=fixture();before=deepcopy((row,ctx,ref))
        result=run_cohort_models([row],evidence_by_chart={'song:1:course:4':ref},personal_contexts={'song:1:course:4':ctx},as_of=now)
        candidate=result['models']['M2'][0]
        self.assertEqual(candidate['target_score'],950000)
        self.assertEqual(candidate['cohortPracticeTarget']['suggestedTargetScore'],930000)
        self.assertEqual(len(result['audit']['M2']['priority']),1)
        self.assertEqual((row,ctx,ref),before)
        for field in ('candidateSha256','bad-source'):
            bad=deepcopy(ctx)
            if field=='bad-source':bad['action']['sourceHash']='other'
            else:bad[field]='other'
            result=run_cohort_models([row],evidence_by_chart={'song:1:course:4':ref},personal_contexts={'song:1:course:4':bad},as_of=now)
            self.assertEqual(result['audit']['M2']['targetsChanged'],0)

    def test_crowns_descriptive_only_and_duplicate_identity_never_ranked(self):
        row,ctx,ref,now=fixture()
        for rows in ([dict(row,target_key='full_combo')],[row,row]):
            result=run_cohort_models(rows,evidence_by_chart={'song:1:course:4':ref},as_of=now)
            self.assertEqual(result['models']['M1'],rows)
            self.assertEqual(result['models']['M2'],rows)
