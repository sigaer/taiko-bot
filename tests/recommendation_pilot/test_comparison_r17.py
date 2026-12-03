from copy import deepcopy
import unittest

from scripts.recommendation_pilot.comparison_r17 import (
    compare_snapshots,render_before_after,compare_predictions,render_prediction_changes,
)


def row(song,target=950000,**fields):
    return dict(song_id=song,level=4,title=f'Synthetic {song}',score=900000,
                target_key='goku',target_score=target,**fields)


def snapshot(sequence,pb=900000):
    return dict(meta=dict(publication=dict(sequence=sequence,commitId=str(sequence)*32),scoreSha256=str(sequence)*64),
        intelligence=dict(rating=10+sequence/10,ratingSamples=30,sixDimensions={'体力':9+sequence/10},
            scoreIndex={'song:1:course:4':dict(pb=pb,title='Synthetic 1',crown={'full_combo':False})}))


def runs(rows):
    return {'goku':{'models':{key:deepcopy(rows) for key in ('M0','R13','M1','M2','M3')}}}


class ComparisonTests(unittest.TestCase):
    def test_personal_prediction_changes_are_distinct_from_actual_pb(self):
        old=row(1);old['targetContextR16']=dict(stableScore=940000,predictedPB=980000,personalAssessment='reasonable')
        old['action']=dict(scoreRevision='synthetic-old-score')
        latest={'goku':{'song:1:course:4':dict(evidence=dict(
            estimate=dict(stableScore=950000,pbScore=985000,currentBestScore=900000),
            prediction=dict(scoreRevision='synthetic-new-score',targetIdentityExcluded=True)))}}
        before=deepcopy((old,latest))
        changes=compare_predictions(runs([old]),latest)
        self.assertEqual(changes[0]['stableEstimateDelta'],10000)
        self.assertEqual(changes[0]['pbEstimateDelta'],5000)
        self.assertEqual(changes[0]['previousScoreRevision'],'synthetic-old-score')
        self.assertEqual(changes[0]['currentScoreRevision'],'synthetic-new-score')
        self.assertTrue(changes[0]['currentTargetIdentityExcluded'])
        self.assertIn('不是实际 PB 变化',render_prediction_changes(changes))
        self.assertEqual((old,latest),before)

    def test_missing_old_displayed_prediction_does_not_get_filled_from_other_model(self):
        hidden=row(2);hidden['targetContextR16']=dict(stableScore=950000,predictedPB=990000)
        history=runs([]);history['goku']['models']['M1']=[hidden]
        latest={'goku':{'song:2:course:4':dict(evidence=dict(
            estimate=dict(stableScore=955000,pbScore=995000),
            prediction=dict(targetIdentityExcluded=True)))}}
        change=compare_predictions(history,latest)[0]
        self.assertEqual(change['previousEvidenceStatus'],'unknown')
        self.assertIsNone(change['previousStableScore'])
        self.assertIsNone(change['stableEstimateDelta'])
        self.assertIsNone(change['pbEstimateDelta'])
        self.assertIsNone(change['previousScoreRevision'])

    def test_sequential_same_m0_and_refreshed_r16_are_distinct_without_mutation(self):
        snaps=[snapshot(1),snapshot(2,960000),snapshot(3,970000)]
        baseline=[{'goku':[row(1),row(2)]},{'goku':[row(2),row(3)]},{'goku':[row(3),row(2,980000)]}]
        history,current=runs(baseline[0]['goku']),runs(baseline[-1]['goku'])
        before=deepcopy((snaps,baseline,history,current))
        result=compare_snapshots(snaps,baseline,history,current)
        self.assertEqual(len(result['m0Transitions']),2)
        first=result['m0Transitions'][0]['modes']['goku']
        self.assertEqual(first['added'],['song:3:course:4'])
        self.assertEqual(first['removed'],['song:1:course:4'])
        self.assertEqual(first['moved'],['song:2:course:4'])
        self.assertEqual(first['completedOriginalGoals'][0]['transition'],'newly_met_observed')
        self.assertEqual(first['completedOriginalGoals'][0]['disposition'],'removed')
        self.assertEqual(result['m0Transitions'][1]['modes']['goku']['targetChanged'],['song:2:course:4'])
        self.assertIn('evidence_refresh',result['historicalComparisonSemantics'])
        self.assertAlmostEqual(result['capabilityChange']['ratingDelta'],.2)
        self.assertEqual((snaps,baseline,history,current),before)

    def test_completed_old_goal_retained_with_new_target_is_not_reported_removed(self):
        snaps=[snapshot(1),snapshot(2,960000)]
        before,after=[row(1)],[row(1,980000)]
        result=compare_snapshots(snaps,[{'goku':before},{'goku':after}],runs(before),runs(after))
        completion=result['m0Transitions'][0]['modes']['goku']['completedOriginalGoals'][0]
        self.assertEqual(completion['disposition'],'retained_with_new_target')
        self.assertEqual(result['m0Transitions'][0]['modes']['goku']['removed'],[])

    def test_unknown_prior_state_never_becomes_newly_achieved(self):
        snaps=[snapshot(1,None),snapshot(2,960000)]
        result=compare_snapshots(snaps,[{'goku':[row(1)]},{'goku':[]}],runs([row(1)]),runs([]))
        completion=result['m0Transitions'][0]['modes']['goku']['completedOriginalGoals'][0]
        self.assertEqual(completion['transition'],'previous_state_unknown')

    def test_crown_completion_requires_crown_evidence_not_high_pb(self):
        snaps=[snapshot(1),snapshot(2,1200000)]
        crown=row(1);crown.update(target_key='full_combo',target_score=None)
        result=compare_snapshots(snaps,[{'goku':[crown]},{'goku':[]}],runs([crown]),runs([]))
        self.assertEqual(result['m0Transitions'][0]['modes']['goku']['completedOriginalGoals'],[])
        snaps[-1]['intelligence']['scoreIndex']['song:1:course:4']['crown']['full_combo']=True
        result=compare_snapshots(snaps,[{'goku':[crown]},{'goku':[]}],runs([crown]),runs([]))
        self.assertEqual(result['m0Transitions'][0]['modes']['goku']['completedOriginalGoals'][0]['transition'],'newly_met_observed')
        self.assertIn('full_combo',render_before_after(result))

    def test_missing_modes_are_reported_and_rendering_keeps_true_source_titles_links(self):
        snaps=[snapshot(1),snapshot(2)]
        old=[row(1)];new=[row(2)]
        result=compare_snapshots(snaps,[{'goku':old},{'goku':new}],runs(old),{'different':runs(new)['goku']})
        self.assertEqual(result['historicalToLatest']['goku']['status'],'unavailable')
        markdown=render_before_after(result)
        self.assertIn('Synthetic 1',markdown)
        self.assertIn('https://viewer.sakura-bot.cn/songs/1?difficulty=4',markdown)
        self.assertIn('成绩与证据刷新',markdown)

    def test_single_snapshot_and_stable_order_have_zero_changes(self):
        snaps=[snapshot(1)];before=[row(1),row(2)]
        result=compare_snapshots(snaps,[{'goku':before}],runs(before),runs(before))
        self.assertEqual(result['m0Transitions'],[])
        self.assertEqual(result['historicalToLatest']['goku']['models']['M1']['rankChanged'],0)
        self.assertEqual(result['capabilityChange']['ratingDelta'],0)

    def test_incomplete_inputs_and_duplicate_identity_reject_ambiguous_comparison(self):
        with self.assertRaises(ValueError):
            compare_snapshots([snapshot(1)],[],{}, {})
        with self.assertRaises(ValueError):
            compare_snapshots([snapshot(1),snapshot(2)],[{'goku':[row(1),row(1)]},{'goku':[]}],{}, {})
        with self.assertRaises(ValueError):
            compare_snapshots([snapshot(1),snapshot(2)],[{'goku':[]},{'other':[]}],{}, {})
