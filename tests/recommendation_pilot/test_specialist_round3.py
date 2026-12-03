from copy import deepcopy
import unittest
from types import SimpleNamespace
from taiko_bot.portfolio.specialist_burst import short_runs
from taiko_bot.portfolio.specialist_v2 import choose,LABELS
from taiko_bot.portfolio.specialist_v2_fit import fit


def events(groups):
    t=0
    rows=[]
    for bar,series in enumerate(groups):
        for i in range(series):
            rows.append(dict(seconds=t,measure=bar,longEpoch=0,delayEpoch=0))
            t+=.065
        t+=.55
    return rows


def fixture():
    chart=SimpleNamespace(chart_id='chart',evidence={'rhythm':{'sourceHash':'bound'}},
                          record=dict(good_cnt=961,ok_cnt=38,ng_cnt=1))
    row=dict(ratios=dict.fromkeys(LABELS,.85),actual=dict.fromkeys(LABELS,9),demand=dict.fromkeys(LABELS,10),
             constants={'speed':10,'burst':12},totalNotes=1000)
    dim=dict(supported=False,description='测试区段',coverage=.06,metrics={'longestSectionSeconds':7})
    struct=dict(status='available',source_hash='bound',chart_id='chart',dimensions={
        d:deepcopy(dim) for d in ('speed','stamina','complex','rhythm')})
    bursts=dict(short_runs(events([8]*6)),sourceHash='bound')
    return chart,row,struct,bursts


class SpecialistRoundThree(unittest.TestCase):
    def test_short_bursts_are_not_a_sustained_stream(self):
        self.assertTrue(short_runs(events([9]*6))['supported'])
        self.assertFalse(short_runs(events([90]*5))['supported'])
        self.assertFalse(short_runs(events([9]))['supported'])
        a=events([7]*6)
        for i,e in enumerate(a):
            e['delayEpoch']=i
        self.assertFalse(short_runs(a)['supported'])

    def test_burst_and_handspeed_are_distinct_goals(self):
        c,r,s,b=fixture()
        self.assertTrue(fit(c,'burst',r,s,b,[])['eligible'])
        self.assertFalse(fit(c,'speed',r,s,b,[])['eligible'])
        r['constants']={'burst':9,'speed':10}
        s['dimensions']['speed'].update(coverage=.28,supported=True)
        self.assertTrue(fit(c,'speed',r,s,b,[])['eligible'])
        self.assertFalse(fit(c,'burst',r,s,b,[])['eligible'])
        r['actual']['speed']=7
        self.assertFalse(fit(c,'speed',r,s,b,[])['eligible'])

    def test_precision_requires_positive_personal_evidence_and_manageable_structure(self):
        c,r,s,b=fixture()
        self.assertTrue(fit(c,'accuracy_power',r,s,b,[])['eligible'])
        r['ratios'].update(complex=.97,burst=.97)
        self.assertFalse(fit(c,'accuracy_power',r,s,b,[])['eligible'])
        r['ratios'].update(complex=.85,burst=.85)
        s['dimensions']['stamina'].update(coverage=.53,supported=True)
        s['dimensions']['complex'].update(coverage=.61,supported=True)
        self.assertFalse(fit(c,'accuracy_power',r,s,b,[])['eligible'])
        self.assertFalse(fit(c,'accuracy_power',r,None,b,[])['eligible'])
        c.record['ok_cnt']=2
        self.assertFalse(fit(c,'accuracy_power',r,s,b,[])['eligible'])

    def test_review_and_identity_boundaries(self):
        c,r,s,b=fixture()
        history=[dict(kind='train_burst',status='REJECT')]
        self.assertFalse(fit(c,'burst',r,s,b,history)['eligible'])
        self.assertTrue(fit(c,'burst',r,s,b,history+[dict(kind='train_burst',status='ACCEPT')])['eligible'])
        incomplete=deepcopy(r)
        del incomplete['ratios']['rhythm']
        self.assertFalse(fit(c,'accuracy_power',incomplete,s,b,[])['eligible'])
        b['sourceHash']='other'
        self.assertFalse(fit(c,'burst',r,s,b,[])['eligible'])
        s['chart_id']='other'
        self.assertFalse(fit(c,'accuracy_power',r,s,b,[])['eligible'])

    def test_quota_and_insufficient_weak_candidates(self):
        axes={d:dict(relativeDeficit=.04 if d in ('speed','burst','accuracy_power') else 0,coverage=30) for d in LABELS}
        def candidates(dims):
            charts={str(i):SimpleNamespace(family=str(i)) for i in range(len(dims))}
            rows={cid:{dims[int(cid)]:dict(eligible=True,actual=9,load=.94,stage='进阶',previous=None)} for cid in charts}
            return choose(rows,axes,charts)
        selected,weak=candidates(list(LABELS))
        self.assertEqual(len(selected),6)
        self.assertEqual(sum(d in weak for _,d in selected),3)
        selected,_=candidates(['complex','rhythm'])
        self.assertEqual(len(selected),2)
