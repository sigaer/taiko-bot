from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
import unittest
from sakura_taiko_core.models.calculation import V2SongData
from taiko_bot.recommendation_pilot.v2_prediction_r18 import V2PBSession, holdout_report
from taiko_bot.recommendation_pilot.personal_rhythm_r18 import split_family
from taiko_bot.recommendation_pilot.actionability import evaluate as original_evaluate
from taiko_bot.recommendation_pilot.actionability_r18 import evaluate, target_action, V2_MODEL
from taiko_bot.recommendation_pilot.cross_validation_r18 import compare_pool
from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare
from taiko_bot.recommendation_pilot.pb_fusion_r18 import run_fusion
from taiko_bot.recommendation_pilot.pb_bot_r18 import bound_rows
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from test_pb_r173 import row, NOW


def fixture():
    rows=[row(i,pb=900000+(i%5)*1000) for i in range(1,81)]
    data={(i,4):V2SongData(i,4,'synthetic',1000,10.,10.,10.,50.,50.,50.,50.,50.) for i in range(1,81)}
    metadata={(i,4):dict(max_combo=1000,initial_points=1000) for i in range(1,81)}
    return rows,dict(dataset=SimpleNamespace(song_map=data,revision='dataset'),metadata=metadata,
        ceilings={k:1000000 for k in metadata},default_ids={},input_revision='same')


def prediction(session, chart):
    scope=row()['prediction']['evidence']['scope']
    return session.predict(chart,scope=scope,feature_cutoff=NOW-timedelta(days=1),as_of=NOW)


class V2Tests(unittest.TestCase):
    def test_twenty_ips_reference_preserves_frozen_core(self):
        from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
        from sakura_taiko_core.recommendation.estimator import _score_ceiling_35ips,ROLL_SPEED_CAP
        chart=dict(max_combo=1000,initial_points=1000,roll_total_seconds=2,balloon_hits=10)
        self.assertEqual(score_ceiling(chart),1005000)
        self.assertEqual(_score_ceiling_35ips(chart),1008000)
        self.assertEqual(ROLL_SPEED_CAP,35)
        special=dict(id=311,level=4,max_combo=1000,initial_points=1000,balloon_hits=444)
        self.assertEqual(score_ceiling(special),1001000)
        self.assertIsNone(score_ceiling(None))
        self.assertIsNone(score_ceiling({'max_combo':1000}))

    def test_no_target_or_holdout_label_leakage(self):
        rows,args=fixture();target=rows[0]['canonicalChartId']
        p=prediction(V2PBSession(rows,**args),target)
        self.assertEqual(p['status'],'available')
        mutated=deepcopy(rows)
        for r in mutated:
            if r['canonicalChartId']==target or split_family('song:'+str(r['song_id']))=='holdout':r['currentPB']=999900
        q=prediction(V2PBSession(mutated,**args),target)
        self.assertEqual((p['predictedPB'],p['stableScoreEstimate'],p['provenance']),
                         (q['predictedPB'],q['stableScoreEstimate'],q['provenance']))
        self.assertNotIn('song:1',p['provenance']['trainingFamilies'])
        self.assertTrue(all(split_family(f)=='train' for f in p['provenance']['trainingFamilies']))

    def test_alias_exclusion_and_unique_families(self):
        rows,args=fixture();args['default_ids']={2:1,3:1}
        p=prediction(V2PBSession(rows,**args),rows[0]['canonicalChartId'])
        neighbors=p['provenance']['neighborEvidence']
        self.assertEqual(len({n['familyId'] for n in neighbors}),len(neighbors))
        self.assertFalse({'song:1:course:4','song:2:course:4','song:3:course:4'} & {n['canonicalChartId'] for n in neighbors})

    def test_missing_inconsistent_sparse_and_out_of_domain(self):
        rows,args=fixture();key=(1,4);chart=rows[0]['canonicalChartId']
        args['metadata'][key]['max_combo']=999
        self.assertEqual(prediction(V2PBSession(rows,**args),chart)['status'],'unavailable')
        rows,args=fixture();args['dataset'].song_map[key]=replace(args['dataset'].song_map[key],rhythm=10000)
        self.assertIn('v2_local_neighbors_insufficient',prediction(V2PBSession(rows,**args),chart)['reasonCodes'])
        self.assertIn('v2_training_family_insufficient',prediction(V2PBSession(rows[:5],**args),chart)['reasonCodes'])

    def test_permutation_deterministic_score_bound_and_no_core_prediction(self):
        rows,args=fixture();chart=rows[0]['canonicalChartId']
        p=prediction(V2PBSession(rows,**args),chart)
        for r in rows:r['prediction']={'predictedPB':1,'stableScoreEstimate':1}
        q=prediction(V2PBSession(list(reversed(rows)),**args),chart)
        self.assertEqual(p,q)
        self.assertTrue(0<p['stableScoreEstimate']<=p['predictedPB']<=p['scoreCeiling'])

    def test_registered_b4_preserves_core_default_and_rejects_bad_evidence(self):
        rows,args=fixture();r=rows[0];r['currentPB']=800000
        p=prediction(V2PBSession(rows,**args),r['canonicalChartId']);r['prediction']=p
        a=target_action(r,p['stableScoreEstimate'],'stable',NOW)
        self.assertEqual(a['actionability']['readiness'],'ready_now')
        self.assertEqual(a['actionability']['confidence']['sourceReliability']['modelVersion'],V2_MODEL)
        self.assertIn('EVALUATOR_UNREGISTERED',original_evaluate(a['action'],p['evidence'],as_of=NOW)['reasonCodes'])
        for field,value in (('sufficiencyRuleRef','bad'),('targetIdentityExcluded',False),('featureCutoff',(NOW-timedelta(days=31)).isoformat())):
            bad=deepcopy(p['evidence']);bad['prediction'][field]=value
            self.assertEqual(evaluate(a['action'],bad,as_of=NOW)['readiness'],'not_actionable')
        self.assertEqual(evaluate(a['action'],p['evidence'],as_of=NOW),a['actionability'])

    def test_v2_only_union_to_bot_and_holdout_manifest(self):
        rows,args=fixture();r=rows[0];r['currentPB']=800000
        session=V2PBSession(rows,**args);predictions={x['canonicalChartId']:prediction(session,x['canonicalChartId']) for x in rows}
        chart=r['canonicalChartId'];p=predictions[chart];current={'songs':[]}
        p['evidence']['scope']['profile']=digest(current)
        cross=compare_pool({chart:r['currentPB']},{},{chart:p},input_revision='same')
        self.assertEqual(cross['rows'][0]['state'],'v2_only')
        r['prediction']=dict(status='unavailable',evidence=None,reasonCodes=[])
        r=prepare(r,None,NOW)
        fusion=run_fusion([r],cross['rows'],{},[],as_of=NOW)
        self.assertEqual(len(fusion['models']['V2 Only']['stable']),1)
        report=dict(schema='bot-r1.8-comparison/1',scoringReference={'rollSpeedIPS':20},source={'currentFingerprint':digest(current)},crossValidation=cross,fusion=fusion)
        self.assertEqual(len(bound_rows(report,current=current,variant='V2 Only',kind='stable',as_of=NOW)),1)
        holdout=holdout_report(predictions,{})
        self.assertGreater(holdout['count'],0)
        self.assertTrue(all(split_family(r['familyId'])=='holdout' for r in holdout['rows']))
        self.assertFalse(holdout['claimedGeneralizationImprovement'])

    def test_v2_only_alias_dedup_uses_v2_family(self):
        rows,args=fixture();args['default_ids']={2:1}
        rows[0]['currentPB']=rows[1]['currentPB']=800000
        session=V2PBSession(rows,**args);chosen=rows[:2]
        predictions={r['canonicalChartId']:prediction(session,r['canonicalChartId']) for r in chosen}
        cross=compare_pool({r['canonicalChartId']:r['currentPB'] for r in chosen},{},predictions,input_revision='same')
        for r in chosen:r['prediction']=dict(status='unavailable',evidence=None,reasonCodes=[])
        fusion=run_fusion([prepare(r,None,NOW) for r in chosen],cross['rows'],{},[],as_of=NOW)
        self.assertEqual(len(fusion['decisions']),2)
        self.assertEqual(len(fusion['models']['V2 Only']['stable']),1)
        self.assertEqual(fusion['models']['V2 Only']['stable'][0]['familyId'],'song:1')
