from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from taiko_bot.recommendation_pilot.actionability import PREDICTION_MODEL,PREDICTION_RULE
from taiko_bot.recommendation_pilot.pb_prediction_r173 import candidates,CorePBSession
from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare,run_pb_models,cohort_context,render_pb

NOW=datetime(2026,11,30,tzinfo=timezone.utc)


def row(song=1,pb=900000,stable=950000,predicted=960000,reliability=.85):
    chart=f'song:{song}:course:4'
    scope=dict(profile='synthetic',region='CN',canonicalChartId=chart,catalogRevision='cat',sourceHash='scoreline-hash',scoreRevision='score',portfolioRevision='profile')
    evidence=dict(scope=scope,identityVerified=True,availability='active',targetSupported=True,knownAt=NOW.isoformat(),evidenceRefs=['synthetic-independent-core'],
        rating=dict(sampleCount=25,modelVersion='core',scoreRevision='score'),
        prediction=dict(modelVersion=PREDICTION_MODEL,sufficiencyRuleRef=PREDICTION_RULE,canonicalChartId=chart,scoreRevision='score',poolKind='same_difficulty',poolCount=25,stableNeighborCount=12,pbNeighborCount=12,targetIdentityExcluded=True,dataSufficiency='ok',featureCutoff=(NOW-timedelta(days=1)).isoformat(),generatedAt=NOW.isoformat(),knownAt=NOW.isoformat()),
        estimate=dict(currentBestScore=pb,stableScore=stable,pbScore=predicted,scoreUpperBound=1100000,reliability=reliability))
    return dict(canonicalChartId=chart,song_id=song,level=4,title=f'Test {song}',star=8,currentPB=pb,crown={'dondaful_combo':True},viewerUrl=f'https://example.test/{song}',
        prediction=dict(status='available',reasonCodes=[],stableScoreEstimate=stable,predictedPB=predicted,stableGain=stable-pb,pbGain=predicted-pb,reliability=reliability,stableNeighborCount=12,pbNeighborCount=12,scoreCeiling=1100000,dataSufficiency='ok',familyId=f'song:{song}',evidence=evidence),sixDimensionMatch={'band':'matched'},technical={'status':'unknown'})


def cohort(ess=50,q=(920000,940000,950000)):
    return dict(allowedUses={'ranking':True},sourceSelection={'selectedSource':'local-userdata'},distribution=dict(distinctPlayerCount=100,effectiveSampleSize=ess,q25=q[0],q50=q[1],q75=q[2]))


class PBTests(unittest.TestCase):
    def test_all_crowns_and_lower_courses_in_pool_not_score_line_limited(self):
        index={f'song:{i}:course:{c}':dict(pb=900000,crown={'dondaful_combo':True}) for i,c in ((1,4),(2,5),(3,2))}
        authority={f'{i}:{c}':dict(chartId=f'song:{i}:course:{c}',sourceSongId=i,difficulty=c,exists=True,policies={'cn_current_playable':{'eligible':True}}) for i,c in ((1,4),(2,5),(3,2))}
        rows,rejected=candidates(index,authority,{})
        self.assertEqual(len(rows),3);self.assertFalse(rejected)
        self.assertTrue(all(r['crown']['dondaful_combo'] for r in rows))
        index['song:4:course:4']={'pb':0}; index['song:5:course:4']={'pb':900000}
        rows,rejected=candidates(index,authority,{})
        self.assertEqual({r['reason'] for r in rejected},{'no_valid_positive_pb','current_cn_catalog_unavailable'})

    def test_stable_and_challenge_use_separate_b4_actions(self):
        r=prepare(row(),cohort(),NOW);result=run_pb_models([r])
        self.assertEqual(result['models']['M0'][0]['selectedAction']['targetScore'],960000)
        self.assertEqual(result['models']['M2'][0]['selectedAction']['targetScore'],950000)
        self.assertEqual(r['dailyAction']['actionability']['readiness'],'ready_now')
        self.assertEqual(r['challengeAction']['actionability']['readiness'],'reasonable_stretch')
        self.assertNotEqual(r['dailyAction']['action']['targetHash'],r['challengeAction']['action']['targetHash'])
        self.assertEqual(result['audit']['M0']['priorityActions'],0) # no ready peers to support A
        self.assertEqual(result['audit']['M2']['priorityActions'],1)

    def test_ceiling_low_reliability_stale_self_inclusion_are_rejected(self):
        for change in ('ceiling','reliability','stale','self'):
            r=row();e=r['prediction']['evidence']
            if change=='ceiling':e['estimate']['scoreUpperBound']=920000
            if change=='reliability':e['estimate']['reliability']=.59
            if change=='stale':e['prediction']['featureCutoff']=(NOW-timedelta(days=31)).isoformat()
            if change=='self':e['prediction']['targetIdentityExcluded']=False
            result=run_pb_models([prepare(r,cohort(90),NOW)])
            self.assertTrue(all(not v for v in result['models'].values()),change)

    def test_completed_or_negative_gain_is_not_new_goal(self):
        r=prepare(row(pb=980000),cohort(),NOW)
        self.assertIn('no_predicted_pb_headroom',r['reasonCodes'])
        self.assertTrue(all(not v for v in run_pb_models([r])['models'].values()))

    def test_group_quantile_never_becomes_target_or_grants_ready(self):
        r=prepare(row(),cohort(q=(1000000,1050000,1090000)),NOW)
        for selected in run_pb_models([r])['models'].values():
            self.assertIn(selected[0]['selectedAction']['targetScore'],(950000,960000))
        self.assertEqual(r['challengeAction']['actionability']['readiness'],'reasonable_stretch')

    def test_ess_tier_only_affects_reference_ranking(self):
        a=prepare(row(1,stable=970000,predicted=980000),cohort(50,q=(910000,920000,930000)),NOW)
        b=prepare(row(2,stable=950000,predicted=960000),cohort(50,q=(890000,960000,990000)),NOW)
        strong=run_pb_models([a,b]);weak=run_pb_models([a,b],strong_ess=60)
        self.assertEqual(strong['models']['M0'][0]['song_id'],1)
        self.assertEqual(strong['models']['M1'][0]['song_id'],2)
        self.assertEqual(weak['models']['M1'][0]['song_id'],1)
        self.assertEqual(cohort_context(row(),cohort(2))['grade'],'unavailable')
        self.assertEqual(cohort_context(row(),cohort(4))['grade'],'limited_reference')

    def test_full_pool_sorted_before_truncation_and_stable_ties(self):
        rows=[prepare(row(i,stable=950000+i*1000,predicted=950000+i*1000),None,NOW) for i in range(1,31)]
        out=run_pb_models(rows)
        self.assertEqual(out['models']['M0'][0]['song_id'],30)
        self.assertEqual(len(out['models']['M0']),20)
        self.assertEqual(out,run_pb_models(rows))
        self.assertEqual(run_pb_models(rows,limit=0)['models']['M0'],[])

    def test_family_dedup_does_not_delete_candidate_evidence(self):
        a=prepare(row(1,predicted=950000),None,NOW);b=prepare(row(2,predicted=950000),None,NOW)
        b['prediction']['familyId']=a['prediction']['familyId']
        original=deepcopy([a,b]);out=run_pb_models([a,b])
        self.assertEqual(len(out['models']['M0']),1);self.assertEqual([a,b],original)

    def test_unknown_technical_evidence_does_not_invent_veto(self):
        r=prepare(row(),None,NOW);out=run_pb_models([r]);self.assertEqual(len(out['models']['M3']),1)
        self.assertIn('稳定目标',render_pb(out['models']['M3']))
        r['technical']={'verifiedPersonalMismatch':True}
        out=run_pb_models([r]);self.assertFalse(out['models']['M3']);self.assertTrue(out['models']['M2'])

    def test_missing_estimate_kept_as_unavailable_not_filled(self):
        r=row();r['prediction']={'status':'unavailable','reasonCodes':['core_insufficient_data'],'evidence':None}
        r=prepare(r,cohort(),NOW);self.assertIsNone(r['dailyAction']);self.assertFalse(run_pb_models([r])['models']['M0'])

    def test_cached_profiles_exclude_alias_in_samples_capacity_and_rating(self):
        from sakura_taiko_core.recommendation.estimator import ScoreEstimatorProfile
        from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
        ids={1:1,101:1};identity=lambda song:_get_recommend_identity_key(song,4,default_ids=ids)
        base=ScoreEstimatorProfile(None,None,None,{(1,4):{},(101,4):{},(2,4):{}},{},{},{},[],
            [SimpleNamespace(identity=identity(i)) for i in (1,101,2)],{},ids)
        session=object.__new__(CorePBSession);session.base=base;session.charts=[]
        session.rating_rows=[SimpleNamespace(song_id=i,level=4) for i in (1,101,2)]
        with patch('taiko_bot.recommendation_pilot.pb_prediction_r173.core._build_estimator_user_profiles',return_value=('stable','pb')) as build:
            profile,ratings=session.profile_for(1,4)
        self.assertEqual([r.song_id for r in ratings],[2])
        self.assertEqual(set(build.call_args.args[1]),{(2,4)})
        self.assertEqual(len(profile.samples),1)
        self.assertEqual(len(profile.best_map),3) # current PB descriptive lookup retained
        self.assertEqual(len(base.samples),3)


if __name__=='__main__':unittest.main()
