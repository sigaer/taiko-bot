from copy import deepcopy
from datetime import timedelta
import unittest
from taiko_bot.recommendation_pilot.decision_r12 import run_refinement,assess_row
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.actionability import compose_priority,target_hash
from test_actionability_r11 import score_fixture


def fixture():
    action,evidence,now=score_fixture()
    row=dict(song_id=1,level=4,title='Synthetic',score=900000,target_score=950000,target_key='synthetic')
    scope=dict(canonicalChartId=action['canonicalChartId'],caseId='synthetic',exactReviewKey='key',
               scoreRevision=action['scoreRevision'],catalogRevision=action['catalogRevision'])
    feedback=dict(scope=deepcopy(scope),evidenceRef='synthetic:feedback',knownAt=now.isoformat(),
        training_value={'value':None},technical_mismatch={'value':None},interest={'value':None},target_assessment={'value':None})
    ctx=dict(scope=scope,feedback=feedback,candidateSha256=digest(row),currentPB=row['score'],targetScore=row['target_score'],
             identity=dict(songId=1,level=4,canonicalChartId=scope['canonicalChartId']),
             chartIdentity={k:action[k] for k in ('canonicalChartId','chartRevision','sourceHash')},
             action=action,evidence=evidence,familyId='synthetic-family')
    return row,ctx,now


class DecisionR12Tests(unittest.TestCase):
    def test_malformed_context_and_wrong_action_evidence_abstain(self):
        row,ctx,now=fixture()
        for key in ('identity','chartIdentity','feedback','crown','structure','evidence'):
            for bad in (None,[],True):
                altered=deepcopy(ctx);altered[key]=bad
                with self.subTest(key=key,bad=bad):
                    result=run_refinement([row],contexts={digest(row):altered},as_of=now)
                    self.assertTrue(all(rows==[row] for rows in result.values()))
        for key in ('sourceHash','chartRevision'):
            altered=deepcopy(ctx);altered['chartIdentity'][key]='changed'
            self.assertEqual(assess_row(row,context=altered,as_of=now)['refinement']['decision']['readiness'],'not_actionable')
        for container,key in (('action','target'),('evidence','estimate'),('feedback','interest')):
            altered=deepcopy(ctx);altered[container][key]=None
            self.assertTrue(all(rows==[row] for rows in run_refinement([row],contexts={digest(row):altered},as_of=now).values()))
        row['target_key']='fc';ctx.update(candidateSha256=digest(row))
        self.assertEqual(assess_row(row,context=ctx,as_of=now)['refinement']['decision']['readiness'],'not_actionable')

    def test_no_evidence_or_changed_input_exact_fallback(self):
        row,ctx,now=fixture()
        for contexts in ({},{digest(row):dict(ctx,candidateSha256='bad')}):
            result=run_refinement([row],contexts=contexts,as_of=now)
            self.assertTrue(all(x==[row] for x in result.values()))
        ctx['feedback']['knownAt']=(now-timedelta(days=31)).isoformat()
        self.assertTrue(all(x==[row] for x in run_refinement([row],contexts={digest(row):ctx},as_of=now).values()))

    def test_owner_technical_veto_and_training_insufficient(self):
        row,ctx,now=fixture();ctx['feedback']['technical_mismatch']['value']='prerequisite_missing'
        out=run_refinement([row],contexts={digest(row):ctx},as_of=now)
        self.assertEqual(out['M0'],[row]);self.assertEqual(out['R1.2-A'],[row])
        self.assertEqual(out['R1.2-B'],[]);self.assertEqual(out['R1.2-C'],[])
        ctx['feedback']['technical_mismatch']['value']=None
        ctx['feedback']['training_value']['value']='insufficient';ctx['trainingDimension']='stamina'
        self.assertEqual(run_refinement([row],contexts={digest(row):ctx},as_of=now)['R1.2-B'],[])

    def test_interest_changes_priority_not_ability_and_stable_order(self):
        row,ctx,now=fixture();ctx['feedback']['interest']['value']='defer';ctx['feedback']['recent_repetition']={'value':True}
        other=dict(row,song_id=2)
        out=run_refinement([row,other],contexts={digest(row):ctx},as_of=now)
        self.assertEqual(out['R1.2-C'][0],other)
        result=out['R1.2-C'][1]['refinement']
        self.assertEqual(result['signals']['technicalFit']['status'],'unknown')
        self.assertEqual(result['signals']['reachability']['status'],'unknown')
        self.assertIn('RECENT_REPETITION_AND_LOW_INTEREST',result['decision']['reasonCodes'])
        self.assertEqual([r['song_id'] for r in out['R1.2-B']],[1,2])

    def test_owner_high_target_only_excludes_combined_model_no_new_score(self):
        row,ctx,now=fixture();ctx['feedback']['target_assessment']['value']='too_high'
        out=run_refinement([row],contexts={digest(row):ctx},as_of=now)
        self.assertEqual(len(out['R1.2-B']),1);self.assertEqual(out['R1.2-C'],[])
        self.assertEqual(out['M0'][0]['target_score'],950000)

    def test_actual_evaluator_remains_authority_and_gate_requires_half_ready(self):
        row,ctx,now=fixture()
        ready=assess_row(row,context=ctx,as_of=now)
        self.assertEqual(ready['refinement']['decision']['readiness'],'ready_now')
        stretchrow=dict(row,song_id=2,target_score=970000)
        stretchctx=deepcopy(ctx);stretchctx.update(candidateSha256=digest(stretchrow),targetScore=970000,familyId='other-family')
        stretchctx['identity']['songId']=2
        stretchctx['action']['target_score']=970000;stretchctx['action']['targetHash']=target_hash(stretchctx['action'])
        stretch=assess_row(stretchrow,context=stretchctx,as_of=now)
        # Their synthetic chart action is deliberately not a second real identity;
        # existing same-canonical de-duplication may shrink A, never lower its gate.
        priority=compose_priority([ready,stretch],limit=5)
        self.assertGreaterEqual(sum(x['actionability']['readiness']=='ready_now' for x in priority)*2,len(priority))
        self.assertEqual(compose_priority([stretch],limit=5),[])
        ctx.pop('evidence')
        self.assertEqual(assess_row(row,context=ctx,as_of=now)['refinement']['decision']['readiness'],'not_actionable')

    def test_completed_targets_removed_only_from_new_decisions(self):
        row,ctx,now=fixture();row['target_score']=row['score']
        out=run_refinement([row],as_of=now)
        self.assertEqual(out['M0'],[row]);self.assertEqual(out['R1.2-A'],[row])
        self.assertEqual(out['R1.2-B'],[]);self.assertEqual(out['R1.2-C'],[])

    def test_feedback_scope_and_candidate_target_cannot_leak(self):
        row,ctx,now=fixture();original=deepcopy(ctx)
        ctx['feedback']['scope']['scoreRevision']='changed'
        out=run_refinement([row],contexts={digest(row):ctx},as_of=now)
        self.assertTrue(all(x==[row] for x in out.values()))
        ctx=original;out=run_refinement([row],contexts={digest(row):ctx},as_of=now)
        self.assertEqual(ctx,original);self.assertNotIn('refinement',row)
