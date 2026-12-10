from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from taiko_bot.recommendation_pilot.intelligence_r19 import (partition, allowed_family, context_for,
    nearest, scales, metrics, GENERAL_FEATURES)
from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration
from taiko_bot.recommendation_pilot.rhythm_features_r19 import extract, augment
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RhythmProfile, combine
from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary, model_agreement, confidence
from taiko_bot.recommendation_pilot.target_engine_r19 import select_targets
from taiko_bot.recommendation_pilot.ranking_r19 import rank
from test_pb_r173 import row, NOW


def observations(size=200, residual=-.02):
    return [dict(canonicalChartId=f'song:{i}:course:{i%2+4}',familyId=f'song:{i}',
        valid=True,actualPB=950000,predictedPB=970000,scoreCeiling=1000000,
        residual=20000,normalizedResidual=residual,features={k:i%13+1 for k in GENERAL_FEATURES},
        course=i%2+4,star=i%10+1,neighborCount=12) for i in range(1,size+1)]


def fixture():
    r=row();r.update(familyId='song:1',scoreCeiling=1100000)
    p=deepcopy(r['prediction']);p.update(provenance={'songFamilyExcluded':True},neighborFamilies=['song:2']*12)
    v2=deepcopy(p);v2.update(stableScoreEstimate=None,stablePBProxy=940000,predictedPB=970000)
    quality={name:dict(status='strong',correctedPB=960000,interval=[945000,975000],normalizedBias=0,
        medianAbsoluteNormalizedError=error,thresholdPolicy={'strongError':.01,'poorError':.03})
        for name,error in (('V1',.008),('V2',.006))}
    rhythm=dict(status='Unknown',perModel={n:dict(status='Unknown',normalizedAdjustment=0) for n in quality})
    return r,{'V1':p,'V2':v2},quality,rhythm


class IntelligenceR19Tests(unittest.TestCase):
    def test_prepared_neighbors_equal_original_distances_order_and_explanations(self):
        import random
        from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex
        data = observations()
        data += [dict(data[0], canonicalChartId='alias:1'), dict(data[1], familyId='song:1')]
        random_values = random.Random(19)
        for i, item in enumerate(data):
            item['features'] = {key: random_values.uniform(-100, 100) for key in GENERAL_FEATURES}
            if i % 7 == 0:
                item['features']['density'] = None
            if i % 11 == 0:
                item['features']['bpm'] = float('nan')
            if i % 13 == 0:
                item['features']['ceiling'] = True
        scale = scales(data, GENERAL_FEATURES)
        index = NeighborIndex(data, scale)
        self.assertTrue(index.vectorized)
        for target in data[:15]:
            for limit in (12, 24, 48, 12, 60):
                self.assertEqual(index.nearest(target, limit), nearest(target, data, scale, limit))
        target = data[1]
        result = index.nearest(target)
        result[0][2].clear()
        self.assertEqual(index.nearest(target), nearest(target, data, scale))
        for i in range(index.CACHE_LIMIT + 10):
            index.nearest(dict(target, familyId=f'new:{i}'))
        self.assertLessEqual(len(index.cache), index.CACHE_LIMIT)
        huge = deepcopy(data)
        huge[0]['features']['density'] = 2 ** 60 + 1
        exact = NeighborIndex(huge, scale)
        self.assertFalse(exact.vectorized)
        self.assertEqual(exact.nearest(target), nearest(target, huge, scale))

    def test_numpy_ordering_matches_the_list_sort_bit_for_bit(self):
        # The numpy path replaces the list sort, family deduplication and explanations;
        # with ordering keys switched off the index takes the original list path (M0).
        import random
        import struct
        from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex

        def bits(result):
            return [(struct.pack('<d', d), id(r), [(n, struct.pack('<d', v)) for n, v in diffs])
                    for d, r, diffs in result]

        names = [f'f{i}' for i in range(37)]
        for seed in range(40):
            rng = random.Random(seed)
            coarse = seed % 2 == 0  # values in 0..3: many exactly equal distances and explanations
            data = [dict(canonicalChartId=f'song:{rng.randrange(60)}:course:{rng.randint(1, 5)}',
                         familyId=f'family:{rng.randrange(rng.choice((5, 40, 400)))}',
                         features={n: None if rng.random() < .15 else
                                   float(rng.randint(0, 3)) if coarse else
                                   rng.choice((rng.uniform(-100, 100), rng.randint(-50, 50))) for n in names})
                    for _ in range(rng.choice((40, 200)))]
            scale = scales(data, names)
            fast, slow = NeighborIndex(data, scale), NeighborIndex(data, scale)
            self.assertTrue(fast.vectorized and fast.ordered)
            slow.ordered = False
            for target in data[:6] + [dict(data[0], familyId='family:new'), dict(data[1], features={})]:
                for limit in (12, 24, 48, 60):
                    self.assertEqual(bits(fast.nearest(target, limit)), bits(slow.nearest(target, limit)))
        mixed = deepcopy(data)
        mixed[0]['canonicalChartId'] = 7  # ids that do not compare keep the list sort
        self.assertFalse(NeighborIndex(mixed, scale).ordered)

    def test_duplicate_family_graph_is_transitive_before_splitting(self):
        from taiko_bot.recommendation_pilot.chart_identity_r19 import merge_family_ids
        result=merge_family_ids({101:1,201:2},[['song:101:course:4','song:2:course:4'],['song:201:course:5','song:3:course:5']])
        self.assertEqual({result[i] for i in (1,2,3,101,201)},{1})

    def test_all_partitions_exclude_target_from_training(self):
        for i in range(1000):
            family=f'song:{i}'
            self.assertFalse(allowed_family(family,context_for(family)))
        self.assertEqual(partition('song:1',{'song:1'}),'train')

    def test_general_residual_does_not_require_rhythm_or_actual_target_pb(self):
        cal=ResidualCalibration(observations())
        target=dict(observations(1)[0],familyId='song:999',actualPB=None)
        result=cal.apply(target)
        self.assertIn(result['status'],('strong','supported'))
        self.assertEqual(result['correctedPB'],950000)
        target['actualPB']=1
        self.assertEqual(result,cal.apply(target))

    def test_calibration_fit_selection_audit_families_disjoint(self):
        cal=ResidualCalibration(observations());d=cal.describe()
        a,b,c=[set(d[k]) for k in ('fittingFamilies','selectionFamilies','auditFamilies')]
        self.assertFalse(a&b or a&c or b&c)
        self.assertEqual(a|b|c,{r['familyId'] for r in observations()})

    def test_similarity_crosses_course_and_star_and_removes_alias_family(self):
        data=observations();target=deepcopy(data[0]);target.update(course=1,star=1)
        duplicated=dict(data[1],familyId=target['familyId'])
        found=nearest(target,data+[duplicated],scales(data,GENERAL_FEATURES),24)
        self.assertEqual(len(found),24)
        self.assertTrue(all(r['familyId']!=target['familyId'] for _,r,_ in found))
        self.assertTrue(any(r['course']!=target['course'] for _,r,_ in found))

    def test_unknown_calibration_never_medium(self):
        r,p,q,fit=fixture()
        q={n:dict(status='unknown') for n in q}
        a=model_agreement(p,q)
        gate=confidence(p,q,a,fit,cohort_summary({},r['currentPB']),r['scoreCeiling'])
        self.assertEqual(gate['level'],'Insufficient')
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertTrue(all(t['executableTarget'] is None for t in result['targets'].values()))

    def test_v2_stable_proxy_cannot_become_a_stable_target(self):
        r,p,q,fit=fixture()
        result=select_targets(r,p,q,fit,variant='V2 Only',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertIsNone(result['targets']['stable']['rawTarget'])
        self.assertIsNone(result['targets']['pb_challenge']['action'])

    def test_model_selection_uses_empirical_error_not_lower_score(self):
        r,p,q,fit=fixture();q['V1']['correctedPB']=950000;q['V2']['correctedPB']=970000
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertEqual(result['targets']['pb_challenge']['sourceModel'],'V2')
        self.assertEqual(result['targets']['pb_challenge']['rawTarget'],970000)

    def test_disjoint_calibrated_intervals_block_challenge(self):
        r,p,q,fit=fixture();q['V1']['interval']=[910000,920000];q['V2']['interval']=[960000,980000]
        self.assertEqual(model_agreement(p,q)['state'],'Divergence')
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertIn('unresolved_model_divergence',result['targets']['pb_challenge']['reasons'])

    def test_unknown_rhythm_keeps_normal_recommendation_possible(self):
        r,p,q,fit=fixture()
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertIsNotNone(result['targets']['stable']['action'])

    def test_cohort_crossing_cannot_substitute_quantile_target(self):
        r,p,q,fit=fixture();r['cohort']=dict(playerCount=100,effectiveSampleSize=80,q25=910000,q50=920000,q75=930000,grade='stronger_reference')
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertTrue(result['targets']['stable']['crossesQ25ToQ75'])
        self.assertIsNone(result['targets']['stable']['action'])
        self.assertNotEqual(result['targets']['stable']['chosenTarget'],920000)
        self.assertEqual(cohort_summary(r['cohort'],900000)['IQR'],20000)

    def test_rhythm_negative_adjusts_target_only_with_replicated_evidence(self):
        r,p,q,fit=fixture();base=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        fit={'status':'Systematic Overprediction','perModel':{'V1':{'status':'Systematic Overprediction','normalizedAdjustment':-.02},'V2':{'status':'Unknown','normalizedAdjustment':0}}}
        changed=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertLess(changed['targets']['stable']['rawTarget'],base['targets']['stable']['rawTarget'])

    def test_one_rhythm_song_cannot_infer_weakness(self):
        cal=ResidualCalibration(observations());profile=RhythmProfile(cal,{})
        result=profile.association(observations(1),observations(1))
        self.assertEqual(result['status'],'Unknown')

    def test_rhythm_actual_color_timing_and_partial_catalog(self):
        raw=b'TITLE:Test\nBPM:120\nCOURSE:Oni\nLEVEL:8\n#START\n1212121212121212,\n#MEASURE 3/4\n111222111222,\n#END\n'
        result=extract(raw,'song:1:course:4',28,8)
        self.assertEqual(result['extractionStatus'],'successful')
        self.assertEqual(result['noteCount'],28)
        self.assertEqual(result['colorSequence'][:4],'DKDK')
        self.assertEqual(result['measures'][1]['signature'],'3/4')
        self.assertTrue(result['localWindows'])
        partial=extract(raw,'song:1:course:4',27,8)
        self.assertEqual(partial['extractionStatus'],'partial')
        self.assertFalse(partial['eligibleForProfile'])

    def test_unsupported_and_failure_are_explicit(self):
        result=extract(b'TITLE:X\nBPM:120\nCOURSE:Oni\nLEVEL:8\n#START\n#BRANCHSTART p,50,80\n#N\n1111,\n#E\n1111,\n#M\n1111,\n#BRANCHEND\n#END','song:1:course:4',4,8)
        self.assertEqual(result['extractionStatus'],'unsupported_format')
        self.assertEqual(extract(b'bad','song:1:course:4',4,8)['status'],'unknown')

    def test_ranking_evidence_precedes_gain_and_deduplicates_family(self):
        r,p,q,fit=fixture();dec=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        weak=deepcopy(r);weak.update(canonicalChartId='song:2:course:4',familyId='song:2',currentPB=10000)
        d2=deepcopy(dec);d2['confidence']='Medium'
        duplicate=deepcopy(r);duplicate['canonicalChartId']='song:101:course:4'
        rows=rank([weak,r,duplicate],{r['canonicalChartId']:{'Full Model':dec},weak['canonicalChartId']:{'Full Model':d2},duplicate['canonicalChartId']:{'Full Model':dec}},'Full Model','stable')
        self.assertEqual(rows[0]['familyId'],r['familyId']);self.assertEqual(len(rows),2)

    def test_score_ceiling_and_no_positive_gain_do_not_emit_action(self):
        r,p,q,fit=fixture();r['currentPB']=1100000
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=1100000,as_of=NOW)
        self.assertTrue(all(t['action'] is None for t in result['targets'].values()))
        r['currentPB']=1100100
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=1100000,as_of=NOW)
        self.assertEqual(result['confidence'],'Insufficient')

    def test_unreplicated_multi_family_negative_signal_does_not_grant_high(self):
        r,p,q,fit=fixture();fit['perModel']['V1'].update(train={'familyCount':3,'q75':-.02,'median':-.03})
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertEqual(result['confidence'],'Medium')
        self.assertEqual(result['personalRhythm']['status'],'Unknown')
        fit['perModel']['V1']['train']['familyCount']=1
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertEqual(result['confidence'],'High')

    def test_stable_never_exceeds_selected_challenge_error_bound(self):
        r,p,q,fit=fixture();q['V1']['status']='supported'
        q['V2']['interval']=[930000,975000]
        result=select_targets(r,p,q,fit,variant='Full Model',ceiling=r['scoreCeiling'],as_of=NOW)
        self.assertEqual(result['targets']['stable']['executableTarget'],930000)
        self.assertIsNone(result['targets']['pb_challenge']['executableTarget'])
        self.assertIn('no_distinct_challenge_above_stable_target',result['targets']['pb_challenge']['reasons'])

    def test_family_filtered_core_capacity_keeps_other_difficulties_out(self):
        from taiko_bot.recommendation_pilot.prediction_r19 import GroupedCoreSession
        from sakura_taiko_core.recommendation.estimator import ScoreEstimatorProfile
        session=object.__new__(GroupedCoreSession)
        session.base=ScoreEstimatorProfile(None,None,None,{(1,4):{},(101,5):{},(2,4):{}},{},{},{},[],
            [SimpleNamespace(song_id=i) for i in (1,101,2)],{},{1:1,101:1})
        session.charts=[];session.rating_rows=[SimpleNamespace(song_id=i,level=4) for i in (1,101,2)]
        session.restrict({'song:1','song:2'})
        with patch('sakura_taiko_core.recommendation.estimator._build_estimator_user_profiles',return_value=('stable','pb')) as build:
            profile,ratings=session.profile_for(1,4)
        self.assertEqual([r.song_id for r in ratings],[2])
        self.assertEqual(set(build.call_args.args[1]),{(2,4)})
        self.assertEqual([s.song_id for s in profile.samples],[2])


if __name__=='__main__':unittest.main()
