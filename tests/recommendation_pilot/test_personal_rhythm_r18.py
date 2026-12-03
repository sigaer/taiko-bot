import unittest
from taiko_bot.recommendation_pilot.personal_rhythm_r18 import build_profile,split_family,personal_fit,comparable
from taiko_bot.recommendation_pilot.pb_fusion_r18 import residual_quality

def sample(i,group=True,actual=940000):
    return dict(canonicalChartId=f'song:{i}:course:4',familyId=f'song:{i}',course=4,star=10,
        actualPB=actual,predictedPB=980000,scoreCeiling=1100000,neighborCount=8,targetIdentityExcluded=True,
        controls=dict(density=70,bpm=200,stamina=70,speed=80,complex=60),
        rhythm=dict(status='available',groups=['mixed_12_24'] if group else ['continuous_16']))

class PersonalTests(unittest.TestCase):
    def test_single_chart_unknown_target_excluded(self):
        r=build_profile([sample(1)],exclude_family='song:1')
        self.assertEqual(r['counts']['usable'],0);self.assertEqual(r['groups']['mixed_12_24']['status'],'unknown')
    def test_holdout_families_replicate_negative_residual(self):
        rows=[sample(i,group=i<80,actual=940000 if i<80 else 980000) for i in range(1,160)]
        r=build_profile(rows,exclude_family='song:1');g=r['groups']['mixed_12_24']
        self.assertEqual(g['status'],'systematic_negative_residual')
        train={v['familyId'] for v in g['trainObservations']};held={v['familyId'] for v in g['holdoutObservations']}
        self.assertFalse(train&held);self.assertNotIn('song:1',train|held)
        self.assertEqual(personal_fit(rows[0]['rhythm'],r)['status'],'mismatch')
    def test_holdout_cannot_create_training_signal(self):
        rows=[sample(i,group=i<80,actual=980000 if split_family(f'song:{i}')=='train' or i>=80 else 900000) for i in range(1,160)]
        self.assertEqual(build_profile(rows)['groups']['mixed_12_24']['status'],'unknown')
    def test_controls_and_missing_features(self):
        rows=[sample(i,group=i<80) for i in range(1,160)]
        for r in rows[79:]:r['controls']['bpm']=400
        self.assertEqual(build_profile(rows)['groups']['mixed_12_24']['status'],'unknown')
        for r in rows:r['controls'].pop('density')
        self.assertEqual(build_profile(rows)['counts']['usable'],0)
    def test_duplicates_not_independent(self):
        self.assertEqual(build_profile([sample(1)]*30+[sample(80,False,980000)]*30)['groups']['mixed_12_24']['status'],'unknown')
    def test_cross_course_star_controls_and_prediction_quality(self):
        rows=[sample(i,group=i<80,actual=940000 if i<80 else 980000) for i in range(1,160)]
        for r in rows[79:]:r.update(course=1,star=1)
        self.assertTrue(comparable(rows[0],rows[79]))
        profile=build_profile(rows,exclude_family='song:1')
        self.assertFalse(profile['controls']['sameCourseAndStar'])
        self.assertEqual(profile['groups']['mixed_12_24']['status'],'systematic_negative_residual')
        self.assertEqual(residual_quality(rows[0],rows[79:])['status'],'supported')
    def test_cross_difficulty_keeps_other_controls(self):
        a,b=sample(1),sample(2);b.update(course=1,star=1)
        self.assertTrue(comparable(a,b))
        b['familyId']=a['familyId'];self.assertFalse(comparable(a,b));b['familyId']='song:2'
        b['scoreCeiling']=1500000;self.assertFalse(comparable(a,b));b['scoreCeiling']=1100000
        b['neighborCount']=2;self.assertFalse(comparable(a,b));b['neighborCount']=8
        b['controls']['density']=1;self.assertFalse(comparable(a,b))
