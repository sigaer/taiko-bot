from copy import deepcopy
import unittest
from taiko_bot.recommendation_pilot.cross_validation_r18 import compare_pool

def prediction(pb=980000):
    return dict(status='available',inputRevision='same',predictedPB=pb,stableScoreEstimate=950000,
        scoreCeiling=1100000,reliability=.8,pbNeighborCount=8,stableNeighborCount=8,
        estimateSemantics=dict(predictedPB='personal-pb-score',stableScoreEstimate='personal-stable-score'))

class CrossTests(unittest.TestCase):
    def test_union_five_states_immutable_outputs(self):
        ids=[f'song:{i}:course:4' for i in range(1,6)]
        a={ids[0]:prediction(),ids[1]:prediction(),ids[2]:prediction()}
        b={ids[0]:prediction(985000),ids[1]:prediction(1000000),ids[3]:prediction()}
        saved=deepcopy((a,b));r=compare_pool(dict.fromkeys(ids,900000),a,b,input_revision='same')
        self.assertEqual([x['state'] for x in r['rows']],['both_agree','both_disagree','v1_only','v2_only','neither_valid'])
        self.assertEqual(r['coverage']['union'],5);self.assertEqual((a,b),saved)
        self.assertTrue(all(not x['predictionsAveraged'] for x in r['rows']))
    def test_missing_semantics_not_agreement(self):
        a=prediction();b=prediction();b['estimateSemantics']={}
        r=compare_pool({'song:1:course:4':900000},{'song:1:course:4':a},{'song:1:course:4':b},input_revision='same')
        self.assertEqual(r['rows'][0]['state'],'both_valid_incomparable')
    def test_revision_identity_nan_pb_scale(self):
        for key,value in [('inputRevision','old'),('canonicalChartId','song:2:course:4'),('predictedPB',float('nan')),('personalPB',800000),('reliability',80)]:
            p=prediction();p[key]=value
            r=compare_pool({'song:1:course:4':900000},{'song:1:course:4':p},{},input_revision='same')
            self.assertEqual(r['rows'][0]['state'],'neither_valid',key)
    def test_v2_only_not_intersected_away(self):
        r=compare_pool({}, {},{'song:9:course:4':prediction()},input_revision='same')
        self.assertEqual(r['coverage']['union'],1);self.assertEqual(r['rows'][0]['state'],'v2_only')
