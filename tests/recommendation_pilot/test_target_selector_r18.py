from copy import deepcopy
import unittest
from test_pb_r173 import row,cohort,NOW
from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare
from taiko_bot.recommendation_pilot.cross_validation_r18 import core_output,compare_pool
from taiko_bot.recommendation_pilot.target_selector_r18 import select_targets
from taiko_bot.recommendation_pilot.pb_fusion_r18 import run_fusion

def inputs(dual=False):
    r=prepare(row(),cohort(q=(910000,980000,990000)),NOW)
    r['prediction']['provenance']={'targetExcludedFromCapacityAndNeighbors':True}
    a=core_output(r,'same');b=deepcopy(a);b['independentAlgorithm']='synthetic-independent-v2'
    c=compare_pool({r['canonicalChartId']:r['currentPB']},{r['canonicalChartId']:a},
        {r['canonicalChartId']:b} if dual else {},input_revision='same')['rows'][0]
    return r,c

def decide(r,c,**kwargs):
    opts=dict(variant='Full Model',rhythm={'status':'available'},fit={'status':'compatible'},
        quality={'V1':{'status':'supported'},'V2':{'status':'supported'}},as_of=NOW)
    opts.update(kwargs);return select_targets(r,c,**opts)

class SelectorTests(unittest.TestCase):
    def test_single_model_keeps_stable(self):
        r,c=inputs();d=decide(r,c)
        self.assertEqual(d['confidence'],'Medium');self.assertEqual(d['targets']['stable']['executableTarget'],950000)
        self.assertIsNone(d['targets']['pb_challenge']['executableTarget']);self.assertIsNone(d['successProbability'])
    def test_lower_reference_ceiling_blocks_without_clipping_original_v1(self):
        r,c=inputs();m=c['models']['V1'];m['referenceScoreCeiling']=940000
        m['modelSpecificEvidence']['referenceScoreCeiling']=940000
        d=decide(r,c)
        self.assertIsNone(d['targets']['stable']['executableTarget'])
        self.assertEqual(d['targets']['stable']['rawTarget'],950000)
        self.assertEqual(m['scoreCeiling'],1100000)
        self.assertIn('modeled_ceiling_exceeded_or_unknown',d['targets']['stable']['reasons'])
    def test_high_dual_allows_b4_challenge(self):
        r,c=inputs(True);d=decide(r,c)
        self.assertEqual(d['confidence'],'High');self.assertEqual(d['targets']['pb_challenge']['executableTarget'],960000)
    def test_low_no_executable_unknown_not_high(self):
        r,c=inputs(True);d=decide(r,c,fit={'status':'mismatch'})
        self.assertEqual(d['confidence'],'Low');self.assertTrue(all(v['executableTarget'] is None for v in d['targets'].values()))
        self.assertEqual(decide(r,c,fit={'status':'unknown'})['confidence'],'Medium')
    def test_cohort_leap_needs_personal_and_technical(self):
        r,c=inputs();r['cohort'].update(q25=910000,q50=920000,q75=930000)
        d=decide(r,c);self.assertIsNone(d['targets']['stable']['executableTarget'])
        self.assertIn('q25_to_above_q75_requires_independent_personal_and_technical_evidence',d['targets']['stable']['reasons'])
        r,c=inputs(True);r['cohort'].update(q25=910000,q50=920000,q75=930000)
        self.assertEqual(decide(r,c)['targets']['stable']['executableTarget'],950000)
    def test_ceiling_stale_unregistered_b4_not_bypassed(self):
        for mode in ('ceiling','stale','v2'):
            r,c=inputs(True)
            for m in c['models'].values():
                if mode=='ceiling':m['scoreCeiling']=940000
                if mode=='stale':m['modelSpecificEvidence']['evidence']['prediction']['featureCutoff']='2025-01-01T00:00:00+00:00'
                if mode=='v2':m['modelSpecificEvidence']['evidence']['prediction']['modelVersion']='unregistered'
            self.assertIsNone(decide(r,c)['targets']['stable']['executableTarget'],mode)
    def test_disagreement_selects_original_minimum(self):
        r,c=inputs(True);c['state']='both_disagree';c['models']['V2']['stableScoreEstimate']=970000
        self.assertEqual(decide(r,c)['targets']['stable']['executableTarget'],950000)
    def test_fusion_seven_variants_immutable(self):
        r,c=inputs();before=deepcopy(r);result=run_fusion([r],[c],{},[],as_of=NOW)
        self.assertEqual(len(result['models']),7);self.assertEqual(r,before)
        self.assertTrue(result['models']['V1 Only']['stable']);self.assertFalse(result['models']['V2 Only']['stable'])
    def test_high_needs_independent_pb_agreement_and_each_model_quality(self):
        r,c=inputs(True)
        self.assertEqual(decide(r,c,quality={'V1':{'status':'supported'}})['confidence'],'Medium')
        del c['differences']['predictedPB']
        self.assertEqual(decide(r,c)['confidence'],'Medium')
