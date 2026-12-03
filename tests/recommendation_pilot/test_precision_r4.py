from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest

from taiko_bot.portfolio.precision_fit import evaluate, structure_issues
from taiko_bot.portfolio.precision_timeline import analyze
from taiko_bot.recommendation_pilot.rhythm_patterns_r18 import extract_rhythm_patterns

SIMPLE='11121112'
FAST='12211212122112211212112112211221'


def sequence(bars):
    raw=('TITLE:Practice\nBPM:120\nOFFSET:0\nCOURSE:Oni\nLEVEL:7\n#START\n'
         +'\n'.join(x if x.startswith('#') else x+',' for x in bars)+'\n#END\n').encode()
    notes=sum(c in '1234' for bar in bars if not bar.startswith('#') for c in bar)
    s=extract_rhythm_patterns(raw,canonical_chart_id='song:999:course:4',expected_notes=notes,expected_level=7)
    assert s['status']=='available'
    return dict(s,extractionStatus='successful',eligibleForProfile=True)


def measure(s):
    return analyze(s,s['canonicalChartId'],s['sourceHash'],s['noteCount'])


class PrecisionTests(unittest.TestCase):
    def test_complete_practice_and_independent_personal_gate(self):
        s=sequence([SIMPLE]*32)
        m=measure(s)
        self.assertGreater(m['whole']['stable'],.95)
        self.assertGreater(m['lastQuarter']['stable'],.95)
        self.assertFalse(m['lastTechnical'])
        n=s['noteCount']
        levels=dict(stamina=.85,speed=.85,burst=.85,rhythm=.85,complex=.85,accuracy_power=.92)
        chart=SimpleNamespace(chart_id=s['canonicalChartId'],evidence={'rhythm':{'sourceHash':s['sourceHash']}},
                              record=dict(good_cnt=n-17,ok_cnt=16,ng_cnt=1))
        profile=dict(coverage=40,relativeDeficit=.04)
        rating=dict(totalNotes=n,actual={'accuracy_power':8},demand={'accuracy_power':9.2},ratios=levels)
        structure=dict(status='available',chart_id=chart.chart_id,source_hash=s['sourceHash'],dimensions={
            d:dict(supported=False,coverage=0) for d in ('speed','stamina','rhythm','complex')})
        def fit():
            return evaluate(chart,profile,rating,structure,m,[])
        self.assertTrue(fit()['eligible'])
        profile['relativeDeficit']=0
        self.assertFalse(fit()['eligible'])
        profile['relativeDeficit']=.04
        levels.update(burst=1.05,complex=1.04)
        self.assertFalse(fit()['eligible'])
        levels.update(burst=.85,complex=.85)
        chart.record['ok_cnt']=12
        self.assertFalse(fit()['eligible'])

    def test_late_pressure_and_major_section_followed_by_easy_outro(self):
        for bars in ([SIMPLE]*26+[FAST]*6,[SIMPLE]*20+[FAST]*3+[SIMPLE]*16,
                     [SIMPLE]*26+[FAST]*4+['#DELAY 35']+[SIMPLE]*4):
            m=measure(sequence(bars))
            self.assertTrue(structure_issues(m))
            self.assertIsNotNone(m['lastTechnical'])
            self.assertAlmostEqual(m['lastQuarter']['seconds'],m['activeSeconds']*.25)

    def test_technical_phrase_crossing_final_quarter_is_clipped(self):
        m=measure(sequence([SIMPLE]*21+[FAST]*4+[SIMPLE]*7))
        tail=m['latePhrases']
        self.assertTrue(tail)
        self.assertTrue(all(r['startSeconds']>=m['activeSeconds']*.75-1e-6 for r in tail))
        self.assertAlmostEqual(min(r['startSeconds'] for r in tail),m['activeSeconds']*.75)

    def test_slow_rhythm_changes_and_short_fragment(self):
        mix=''.join('1' if i in (0,3,7,10,14,17,21,24,28,31,35,38,42,45) else '0' for i in range(48))
        m=measure(sequence([SIMPLE]*18+['#BPMCHANGE 90']+[mix]*5+['#BPMCHANGE 120']+[SIMPLE]*20))
        self.assertTrue(structure_issues(m))
        self.assertGreater(m['lastTechnical']['gridChangesPer100'],20)
        self.assertTrue(structure_issues(measure(sequence([SIMPLE]*2))))
        m=measure(sequence(['1110111011101110']*24))
        self.assertGreater(len(m['allTimingTransitions']),len(m['transitionPositions']))

    def test_regular_colour_changes_need_independent_fast_intervals(self):
        for pattern in ('11111111','11221122'):
            m=measure(sequence(['#BPMCHANGE 202']+[pattern]*24))
            self.assertEqual(m['whole']['competing']['complex'],0)
            self.assertFalse(structure_issues(m))
        fast=measure(sequence([SIMPLE]*24+[FAST]*5))
        self.assertGreater(fast['lastFourBars']['competing']['complex'],.8)
        self.assertTrue(structure_issues(fast))

    def test_binding_and_completeness(self):
        s=sequence([SIMPLE]*20)
        for key,value in [('sourceHash','changed'),('noteCount',1),('canonicalChartId','song:998:course:4'),
                          ('eligibleForProfile',False),('intervals',s['intervals'][:-1])]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                analyze(dict(s,**{key:value}),s['canonicalChartId'],s['sourceHash'],s['noteCount'])
        bad=deepcopy(s)
        bad['intervals'][5]['beatDistance']='1/64'
        with self.assertRaises(ValueError):
            measure(bad)
