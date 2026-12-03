from copy import deepcopy
import unittest
from scripts.recommendation_pilot.review_material_r17 import prepare_material


class MaterialTests(unittest.TestCase):
    def test_exact_catalog_titles_meaningful_update_sampling_and_unchanged_models(self):
        rows=[dict(song_id=i,level=4,title='Synthetic '+str(i),score=800000,target_score=900000,
                   targetContextR16=dict(personalAssessment='too_low' if i==12 else 'unknown')) for i in range(1,13)]
        details={f'song:{i}:course:4':dict(title='Synthetic '+str(i),availability='active',
                 technicalStructure=None,personalPrediction=None) for i in range(1,13)}
        scores={f'song:{i}:course:4':dict(songId=i,course=4,pb=800000,title=None) for i in range(1,13)}
        changes=[dict(canonicalChartId='song:1:course:4',newlyObserved=False,pbDelta=0,
                      crownChanges={'clear':dict(previous=True,current=True)}),
                 dict(canonicalChartId='song:11:course:4',newlyObserved=False,pbDelta=20000,
                      crownChanges={'clear':dict(previous=True,current=True)})]
        report=dict(latestIntelligence=dict(scoreIndex=deepcopy(scores)),snapshots=[dict(intelligence=dict(scoreIndex=scores))],
            rowDetails={'goku':details},historicalCases=[dict(canonicalChartId='song:2:course:4')],
            scoreUpdates=[dict(changes=changes)],runs={'goku':dict(models={m:deepcopy(rows) for m in ('M0','M1','M2','M3')},audit={})})
        authority=dict(charts={f'{i}:4':dict(policies=dict(cn_current_playable=dict(eligible=i!=3,
                         reasons=['OFFICIAL_DIFFICULTY_NOT_OFFERED'] if i==3 else []))) for i in range(1,13)})
        original=deepcopy(report['runs'])
        prepare_material(report,[dict(id=i,song_name='Exact '+str(i)) for i in range(1,13)],authority)
        self.assertEqual(report['runs'],original)
        self.assertEqual(report['latestIntelligence']['scoreIndex']['song:1:course:4']['title'],'Exact 1')
        self.assertEqual(report['rowDetails']['goku']['song:3:course:4']['availability'],'unavailable')
        self.assertEqual([c['chart'] for c in report['detailedCases'][:2]],['song:12:course:4','song:11:course:4'])
        self.assertNotIn('song:2:course:4',{c['chart'] for c in report['detailedCases']})
        self.assertNotIn('song:3:course:4',{c['chart'] for c in report['detailedCases']})
        self.assertEqual(len(report['detailedCases']),10)
