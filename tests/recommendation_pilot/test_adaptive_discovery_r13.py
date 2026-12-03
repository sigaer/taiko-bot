from copy import deepcopy
import unittest

from taiko_bot.recommendation_pilot.adaptive_discovery_r13 import run_adaptive
from taiko_bot.recommendation_pilot.actionability import target_hash
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.six_dimension_r13 import VERSION
from test_decision_r12 import fixture as original_fixture
from test_training_match_r13 import fixture as training_fixture


def fixture():
    original,context,now=original_fixture()
    context['feedback']['technical_mismatch']['value']='prerequisite_missing'
    candidate,player,_=training_fixture()
    old=candidate['scope']['canonicalChartId'];new='song:2002:course:4'
    def replace(value):
        if isinstance(value,dict): return {k:replace(v) for k,v in value.items()}
        if isinstance(value,list): return [replace(v) for v in value]
        return new if value==old else value
    candidate,player=replace(candidate),replace(player)
    candidate['action']['targetHash']=target_hash(candidate['action'])
    candidate['evidence']['loadFit']['targetHash']=candidate['action']['targetHash']
    row=dict(song_id=2002,level=4,title='Synthetic independent alternative',score=900000)
    candidate.update(candidateSha256=digest(row),currentPB=row['score'],targetScore=None,
        availability='active',familyId='synthetic:alternative-family',
        identity=dict(songId=2002,level=4,canonicalChartId=new),
        sixDimensionMatch=dict(version=VERSION,status='available',band='matched',targetDimension='stamina',
            targetAxis=dict(distanceFromReference=0),offAxis=dict(band='within-capacity',worstRatio=1)))
    return original,context,row,candidate,player,now


def compare(original,context,row,candidate,player,now):
    return run_adaptive([original],contexts={digest(original):context},candidate_pool=[row],
        candidate_contexts={digest(row):candidate},player_evidence=player,
        target_dimension='stamina',as_of=now)


class AdaptiveDiscoveryTests(unittest.TestCase):
    def test_veto_triggers_independent_new_chart_and_preserves_comparisons(self):
        args=fixture();before=deepcopy(args)
        result=compare(*args)
        self.assertEqual(result['models']['M0'],[args[0]])
        self.assertEqual(result['models']['R1.2'],[])
        self.assertEqual(result['discovery']['replacements'],1)
        replacement=result['models']['R1.3'][0]
        self.assertEqual(replacement['song_id'],2002)
        self.assertEqual(replacement['actionability']['readiness'],'ready_now')
        self.assertEqual(replacement['adaptive']['cohort']['status'],'unavailable')
        self.assertEqual(replacement.get('target_score'),None)
        self.assertEqual(before,args)

    def test_missing_independent_evidence_never_fills_hole(self):
        args=list(fixture())
        for missing in ('referenceCharts','prerequisites'):
            sample=deepcopy(args);sample[4].pop(missing)
            result=compare(*sample)
            self.assertEqual(result['models']['R1.3'],[])
            self.assertEqual(result['discovery']['considered'],1)
        sample=deepcopy(args);sample[3]['sixDimensionMatch']['band']='over-demand'
        self.assertEqual(compare(*sample)['models']['R1.3'],[])

    def test_no_veto_no_expensive_recall(self):
        original,context,row,candidate,player,now=fixture()
        context['feedback']['technical_mismatch']['value']=None
        def forbidden(): raise AssertionError('No reason to expand pool')
        result=run_adaptive([original],contexts={digest(original):context},candidate_pool=forbidden,
                            target_dimension='stamina',as_of=now)
        self.assertFalse(result['discovery']['triggered'])

    def test_sole_stretch_does_not_pass_half_ready_gate(self):
        sample=list(fixture())
        sample[3]['evidence']['loadFit']['target_score']=970000
        result=compare(*sample)
        self.assertEqual(result['discovery']['replacements'],0)
        self.assertEqual(result['models']['R1.3'],[])

    def test_dedup_identity_target_snapshot_and_malformed_contexts(self):
        args=list(fixture())
        changes=[{'candidateSha256':'wrong'},{'scope':None},{'familyId':[]},{'crown':None},
                 {'cohortArguments':{'as_of':'bad'}},{'availability':'unknown'},
                 {'currentPB':1},{'targetScore':1},{'familyId':'synthetic-family'}]
        for change in changes:
            sample=deepcopy(args);sample[3].update(change)
            with self.subTest(change=change):
                self.assertEqual(compare(*sample)['models']['R1.3'],[])

    def test_pool_bounded_and_unsupported_modes_abstain(self):
        original,context,row,candidate,player,now=fixture()
        def bounded_source():
            for _ in range(60): yield row
            raise AssertionError('Discovery read beyond the 60-row budget')
        result=run_adaptive([original],contexts={digest(original):context},candidate_pool=bounded_source,
            candidate_contexts={digest(row):candidate},player_evidence=player,target_dimension='stamina',as_of=now)
        self.assertEqual(result['discovery']['considered'],60)
        self.assertEqual(result['discovery']['replacements'],1)
        result=run_adaptive([original],contexts={digest(original):context},candidate_pool=[row],as_of=now)
        self.assertEqual(result['discovery']['status'],'dedicated_replacement_provider_unavailable')

    def test_independent_action_estimate_must_match_current_pb(self):
        sample=list(fixture())
        sample[3]['evidence']['estimate']['currentBestScore']=899000
        result=compare(*sample)
        self.assertEqual(result['models']['R1.3'],[])
        self.assertIn('PERSONAL_LOAD_FIT_PB_MISMATCH',result['discovery']['decisions'][0]['reasonCodes'])
