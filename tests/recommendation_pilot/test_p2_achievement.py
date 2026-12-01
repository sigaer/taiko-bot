from dataclasses import replace
from datetime import timedelta
import unittest

from taiko_bot.portfolio import achievement_p2 as achievement
from taiko_bot.portfolio.achievement_p2_inputs import _judgements, eval_core
from taiko_bot.portfolio.contracts import plain
from test_portfolio_crown import NOW, chart, gauge_evidence, snapshot


def setup(charts, *, approved=(), excluded=(), index=None):
    rows = {}
    for c in charts:
        k = achievement.next_crown(c.record)
        if not k:
            continue
        core = None
        if k != 'clear' and c.chart_id not in excluded:
            core = dict(kind=k, index=(index or {}).get(k,80), gap='可+不可 1', primary=1, secondary=1)
        rows[c.chart_id] = dict(kind=k, core=core, exclusion=None if core else 'verified_evidence_needed',
                                difficulty_fit={'within_dimension_limits':True}, personal_capability={'played':20})
    approved_rows = {}
    for c in approved:
        k=achievement.next_crown(c.record)
        approved_rows[c.chart_id] = dict(kind=k, evidence=dict(details=dict(core=rows[c.chart_id]['core'])))
    s = snapshot(charts)
    material = dict(rows=rows,approved=approved_rows,publication=s.publication,
                    fingerprint=s.fingerprint,catalog_revision=s.catalog_revision)
    return replace(s,context={'achievement_p2':material})


class AchievementPhase2Tests(unittest.TestCase):
    def test_two_attempt_clear_window_requires_consistent_unsatisfied_gauges(self):
        c=chart(5,(0,0,0))
        for field,value in [('gauge',None),('gauge',80),('requirementRef','other'),('clearRequirement',79)]:
            source=gauge_evidence(c.chart_id)
            source['evidence']['attempts'].pop()
            source['evidence']['attempts'][1][field]=value
            current=replace(c,evidence={'crown_attempts':source})
            with self.subTest(field=field,value=value):
                self.assertFalse(achievement.generate(setup([current])).candidates)

    def test_completed_gauge_window_from_private_input_remains_bound_and_expires(self):
        from scripts.recommendation_pilot.phase2_inputs import attach_crown_observations
        from taiko_bot.portfolio.bot import valid_evidence
        c=chart(5,(0,0,0))
        archive=dict(principal='owner',publication='pub',fingerprint='user',catalog_revision='catalog')
        windows=dict(archive,charts={c.chart_id:gauge_evidence(c.chart_id)})
        charts=attach_crown_observations([c],windows,archive)
        with self.assertRaises(ValueError):
            attach_crown_observations([c],dict(windows,principal='other'),archive)
        s=setup(charts)
        now=NOW+timedelta(days=1)
        s=replace(s,fingerprint='user',as_of=now.isoformat(),context=dict(score_revision='score',
                  achievement_p2=dict(s.context['achievement_p2'],fingerprint='user')))
        goal,=achievement.generate(s).candidates
        self.assertEqual(goal.kind,'clear')
        self.assertFalse(goal.evidence.b4)
        self.assertIn('通关线 80',goal.reason)
        display=[dict(goals=[plain(goal)])]
        self.assertTrue(valid_evidence(display,now))
        later=NOW+timedelta(days=31)
        self.assertFalse(valid_evidence(display,later))
        self.assertFalse(achievement.generate(replace(s,as_of=later.isoformat())).candidates)

    def test_six_approved_df_remain_eligible_and_covered_by_fc(self):
        df=[chart(i,(1,1,0)) for i in range(1,7)]
        fc=chart(11,(1,0,0))
        result=achievement.generate(setup([*df,fc],approved=df,index={'full_combo':1,'dondaful_combo':100}))
        counts=result.diagnostics['pools']
        self.assertEqual(counts['full_combo'],dict(candidate=1,admitted=1,selected=1))
        self.assertEqual(counts['dondaful_combo'],dict(candidate=6,admitted=6,selected=5))
        self.assertEqual(len(result.diagnostics['accepted_pool']),6)
        self.assertEqual(len(result.diagnostics['accepted_reserves']),1)
        self.assertEqual({a.chart_id for a in result.candidates if a.kind=='dondaful_combo'},
                         {r['chart_id'] for r in result.diagnostics['accepted_pool'] if r['selected']})
        for a in result.candidates:
            if a.kind=='dondaful_combo':
                self.assertEqual(a.reason,'现有全良 DF评估结合个人能力和谱面要求，成绩记录中的差距为可+不可 1。')
                self.assertEqual(plain(a.evidence.details)['core']['index'],100)

    def test_single_pool_and_unsupported_clear_preserve_shortfall(self):
        df, clear, unknown, done = chart(1,(2,1,0)),chart(2,(0,0,0)),chart(3,(None,0,0)),chart(4,(0,0,1))
        result=achievement.generate(setup([df,clear,unknown,done]))
        self.assertEqual([a.kind for a in result.candidates],['dondaful_combo'])
        self.assertEqual(result.diagnostics['shortfall'],5)
        self.assertEqual(result.diagnostics['pools']['clear'],dict(candidate=1,admitted=0,selected=0))
        self.assertTrue(result.diagnostics['evaluations'][unknown.chart_id]['exclusion'])
        self.assertEqual(result.diagnostics['evaluations'][done.chart_id]['exclusion'],'already_dondaful')
        self.assertIn('一种',result.diagnostics['composition_reason'])

    def test_diversity_only_from_admitted_charts_including_clear(self):
        clear=chart(99,(0,0,0))
        clear=replace(clear,evidence={'crown_attempts':gauge_evidence(clear.chart_id)})
        fc=[chart(i,(2,0,0)) for i in range(10,26)]
        df=[chart(51,(0,1,0)),chart(52,(2,3,0))]
        result=achievement.generate(setup([*df,*fc,clear],excluded=[df[0].chart_id]))
        self.assertEqual(len(result.candidates),6)
        counts=result.diagnostics['pools']
        self.assertEqual([counts[k]['selected'] for k in achievement.FIELDS],[1,4,1])
        actual=[a for a in result.candidates if a.kind=='clear'][0]
        self.assertEqual(actual.lifecycle.field,'clear_cnt')
        self.assertEqual(result.diagnostics['evaluations'][actual.chart_id]['remaining_gap']['remaining'],1)
        self.assertNotIn(df[0].chart_id,{a.chart_id for a in result.candidates})

    def test_same_family_variants_do_not_mask_a_possible_second_type(self):
        only_fc=chart(4,(1,0,0))
        df0=replace(chart(5,(1,1,0)),family=only_fc.family)
        df1=chart(6,(1,1,0))
        result=achievement.generate(setup([only_fc,df0,df1]))
        self.assertEqual({a.chart_id for a in result.candidates},{only_fc.chart_id,df1.chart_id})

    def test_changed_snapshot_or_next_goal_cannot_reuse_old_qualification(self):
        df=chart(1,(0,1,0))
        s=setup([df],approved=[df])
        after=replace(df,record=dict(plain(df.record),dondaful_combo_cnt=1))
        result=achievement.generate(replace(s,charts=[after]))
        self.assertFalse(result.candidates)
        self.assertFalse(result.diagnostics['accepted_pool'][0]['eligible'])
        self.assertFalse(achievement.generate(replace(s,publication='later')).candidates)

    def test_bound_judgements_required_for_fc_df_and_pb_never_substitutes(self):
        c=chart(1,(2,1,0))
        self.assertIsNone(_judgements(c,60))
        current=dict(plain(c.record),good_cnt=40,ok_cnt=1,ng_cnt=0,combo_cnt=41)
        current=replace(c,record=current)
        for total,expected in [(42,'incomplete_or_inconsistent_judgements'),(41,'missing_personal_profile_or_demand')]:
            observation=eval_core(current,'dondaful_combo',{'max_combo':total},None,None,None)
            self.assertEqual(observation['exclusion'],expected)
        no_gauge=eval_core(c,'clear',{},None,None,None)
        self.assertEqual(no_gauge['exclusion'],'verified_gauge_and_requirement_needed')

    def test_invalid_nonzero_crown_or_missing_higher_counter(self):
        for counters,kind in [((0,0,0),'clear'),((3,0,0),'full_combo'),((0,1,0),'dondaful_combo'),
                              ((0,0,1),None),((1,None,0),None)]:
            c=chart(5,counters)
            self.assertEqual(achievement.next_crown(c.record),kind)
