from copy import deepcopy
import unittest

from taiko_bot.recommendation_pilot.cohort_models_r15 import run_models_r15
from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
from test_cohort_models_r15 import row, ref, NOW
from test_target_context_r16 import inputs


class CohortModelsR16Tests(unittest.TestCase):
    def test_small_step_above_q75_precedes_large_jump_and_full_pool_precedes_limit(self):
        base = [row(i) for i in range(1,21)]
        extra = dict(row(21), score=940000, target_score=960000)
        refs = {f'song:{i}:course:4':ref(i) for i in range(1,22)}
        out = run_models_r16(base, candidate_pool=[extra], evidence_by_chart=refs, as_of=NOW)
        self.assertEqual(out['models']['M1'][0]['song_id'], 21)
        self.assertEqual(len(out['evaluatedModels']['M1']), 21)
        self.assertEqual(len(out['models']['M1']), 20)
        context = out['models']['M1'][0]['targetContextR16']
        self.assertEqual(context['targetPosition']['band'], 'above_q75')
        self.assertEqual(context['personalAssessment'], 'unknown')
        self.assertEqual(out['audit']['M1']['priority'], [])

    def test_same_group_band_distinguishes_pb_gap_stably_without_weighted_score(self):
        rows = [dict(row(1),score=700000), dict(row(2),score=900000)]
        refs = {f'song:{i}:course:4':ref(i) for i in (1,2)}
        a = run_models_r16(rows, evidence_by_chart=refs, as_of=NOW)
        b = run_models_r16(rows, evidence_by_chart=deepcopy(refs), as_of=NOW)
        self.assertEqual(a,b)
        self.assertEqual([r['song_id'] for r in a['models']['M1']], [2,1])
        self.assertTrue(a['models']['M1'][1]['qualityR16']['signals']['crossesReferenceSpan'])
        self.assertEqual(a['models']['M1'][1]['targetContextR16']['personalAssessment'], 'unknown')

    def test_no_low_pb_only_training_boost_and_unplayed_zero_is_unknown(self):
        rows = [dict(row(1),score=850000,target_score=None), dict(row(2),score=100000,target_score=None),
                dict(row(3),score=0,is_unplayed=True)]
        refs = {f'song:{i}:course:4':ref(i) for i in (1,2,3)}
        out = run_models_r16(rows, evidence_by_chart=refs, as_of=NOW)
        self.assertEqual([r['song_id'] for r in out['models']['M1']], [1,2,3])
        self.assertIsNone(out['models']['M1'][2]['targetContextR16']['relativeGap'])
        self.assertEqual(out['models']['M1'][2]['targetContextR16']['currentPosition']['band'], 'unknown')

    def test_originals_and_r15_unchanged_and_missing_evidence_is_transparent(self):
        rows = [row(1),row(2)]; pool=[row(3)]
        old = run_models_r15(rows,candidate_pool=pool,as_of=NOW)
        before = deepcopy((rows,pool))
        out = run_models_r16(rows,candidate_pool=pool,as_of=NOW)
        self.assertEqual(out['models']['M0'],rows)
        self.assertEqual(out['models']['R13'],rows)
        self.assertEqual((rows,pool),before)
        self.assertEqual(run_models_r15(rows,candidate_pool=pool,as_of=NOW),old)
        self.assertEqual(out['audit']['M1']['participatingCharts'],[])
        self.assertEqual([r['song_id'] for r in out['models']['M1']], [1,2,3])

    def test_hybrid_technical_veto_never_resurrected_by_reference_or_daily_step(self):
        rows = [row(1),row(2)]
        out = run_models_r16(rows,candidate_pool=rows+[row(3)],r13_rows=[row(2)],
            technical_by_chart={'song:3:course:4':{'prerequisites':{'status':'blocked'}}},
            evidence_by_chart={f'song:{i}:course:4':ref(i) for i in (1,2,3)},as_of=NOW)
        self.assertEqual([r['song_id'] for r in out['models']['M3']],[2])
        self.assertEqual({r['reason'] for r in out['audit']['M3']['removed']},
                         {'R13_ORIGINAL_VETO','EXPLICIT_TECHNICAL_VETO'})

    def test_personal_high_goal_m1_exclusion_and_separate_b4_daily_calibration(self):
        source,context,reference,now = inputs(1000000)
        key = reference['distribution']['canonicalChartId']
        out = run_models_r16([source],evidence_by_chart={key:reference},personal_by_chart={key:context},as_of=now)
        self.assertEqual(out['models']['M1'], [])
        for model in ('M2','M3'):
            self.assertEqual(out['models'][model][0]['target_score'], 1000000)
            self.assertEqual(out['audit'][model]['targetsChanged'],1)
            priority = out['audit'][model]['priority']
            self.assertEqual(len(priority),1)
            self.assertEqual(priority[0]['target_score'],960000)
            self.assertEqual(priority[0]['originalTargetScore'],1000000)
            self.assertEqual(priority[0]['actionability']['readiness'],'ready_now')

    def test_r13_annotation_can_reuse_exact_action_but_changed_pb_cannot(self):
        source,context,reference,now = inputs(901000)
        key = reference['distribution']['canonicalChartId']
        annotated = dict(source, adaptive={'role':'retained'})
        out = run_models_r16([source],r13_rows=[annotated],personal_by_chart={key:context},as_of=now)
        self.assertEqual(out['audit']['M3']['targetsChanged'],1)
        annotated['score'] -= 1
        out = run_models_r16([source],r13_rows=[annotated],personal_by_chart={key:context},as_of=now)
        self.assertEqual(out['audit']['M3']['targetsChanged'],0)

    def test_crowns_do_not_use_normal_score_position_or_remove_on_pb(self):
        crown = dict(row(1),target_key='full_combo',score=1000000)
        out = run_models_r16([crown],evidence_by_chart={'song:1:course:4':ref(1)},as_of=NOW)
        self.assertEqual(len(out['models']['M1']),1)
        self.assertEqual(out['audit']['M1']['participatingCharts'],[])
        self.assertEqual(out['models']['M1'][0]['targetContextR16']['personalReasonCodes'],
                         ['CROWN_REQUIRES_INDEPENDENT_EVALUATOR'])

    def test_normalized_fit_changes_composition_without_inventing_training(self):
        rows = [row(1),row(2)]
        technical = {'song:1:course:4':{'sixDimensionMatch':{
            'version':'bot-r1.3-six-dimension/1','status':'available','band':'over-demand',
            'targetAxis':{'distanceFromReference':.4}}}}
        out = run_models_r16(rows,technical_by_chart=technical,as_of=NOW)
        self.assertEqual([r['song_id'] for r in out['models']['M1']],[2])
        self.assertEqual(out['audit']['M1']['qualityExcludedCharts'],['song:1:course:4'])
        self.assertEqual(out['audit']['M1']['priority'],[])

    def test_m2_isolates_rank_from_target_context(self):
        rows = [row(1),dict(row(2),score=940000,target_score=960000)]
        out = run_models_r16(rows,evidence_by_chart={f'song:{i}:course:4':ref(i) for i in (1,2)},as_of=NOW)
        self.assertEqual([r['song_id'] for r in out['models']['M2']],[1,2])
        self.assertEqual(out['audit']['M2']['rankChanged'],0)
        self.assertEqual(out['audit']['M2']['targetsChanged'],0)
        self.assertEqual(out['audit']['M2']['originalTargetsChanged'],0)

    def test_known_too_small_step_does_not_win_m1_only_because_gap_is_tiny(self):
        source,context,reference,now = inputs(901000)
        chart = reference['distribution']['canonicalChartId']
        other = dict(row(50),score=900000,target_score=930000)
        result = run_models_r16([source,other],personal_by_chart={chart:context},
            evidence_by_chart={chart:reference,'song:50:course:4':ref(50)},as_of=now)
        self.assertEqual(result['models']['M1'][0]['song_id'],50)
        self.assertIn('ORIGINAL_STEP_SMALL_RELATIVE_TO_PERSONAL_STABLE',
                      result['models']['M1'][1]['qualityR16']['reasons'])

    def test_expansion_annotations_do_not_break_bound_personal_candidate(self):
        source,context,reference,now = inputs(1000000)
        key = reference['distribution']['canonicalChartId']
        out = run_models_r16([],candidate_pool=[source],personal_by_chart={key:context},as_of=now)
        self.assertEqual(out['audit']['M2']['targetsChanged'],1)

    def test_diversity_never_brings_lower_tier_before_valid_matched_steps(self):
        rows = [dict(row(i),star=10) for i in range(1,22)]
        rows.append(dict(row(30),star=9,is_in_strict_range=False))
        out = run_models_r16(rows[:20],candidate_pool=rows[20:],as_of=NOW)
        self.assertNotIn(30,[r['song_id'] for r in out['models']['M1']])
