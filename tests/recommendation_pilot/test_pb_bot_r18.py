from copy import deepcopy
from datetime import timedelta
import unittest
from test_target_selector_r18 import inputs,NOW
from taiko_bot.recommendation_pilot.pb_fusion_r18 import run_fusion
from taiko_bot.recommendation_pilot.pb_bot_r18 import parse,bound_rows,handle
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest

class BotTests(unittest.TestCase):
    def test_explicit_parser_no_material(self):
        self.assertEqual(parse('试点 R1.8 Full PB'),('Full Model','stable',1))
        self.assertEqual(parse('试点 R1.8 V2 PB challenge 2'),('V2 Only','pb_challenge',2))
        for s in ('试点 R1.8 M0 PB','试点 R1.8 Full PB 2','试点 R1.8 Full PB stable 9'):
            with self.assertRaises(ValueError):parse(s)
        self.assertIn('尚无',handle('试点 R1.8 Full PB',current={},root='',bundle_path=None,verify=lambda:None))
    def test_bound_current_staleness_and_low(self):
        r,c=inputs();current={'songs':[]};fingerprint=digest(current)
        for m in c['models'].values():
            p=m['modelSpecificEvidence'];p['referenceRollSpeedIPS']=20
            if p.get('evidence'):p['evidence']['scope']['profile']=fingerprint
        fusion=run_fusion([r],[c],{},[],as_of=NOW)
        report=dict(schema='bot-r1.8-comparison/1',scoringReference={'rollSpeedIPS':20},source={'currentFingerprint':fingerprint},crossValidation={'rows':[c]},fusion=fusion)
        options=dict(current=current,variant='Full Model',kind='stable',as_of=NOW)
        self.assertEqual(len(bound_rows(report,**options)),1)
        old=deepcopy(report);old['scoringReference']['rollSpeedIPS']=35
        with self.assertRaises(ValueError):bound_rows(old,**options)
        self.assertFalse(bound_rows(report,**dict(options,as_of=NOW+timedelta(days=40))))
        with self.assertRaises(ValueError):bound_rows(report,**dict(options,current={'songs':[{}]}))
        c['models']['V1']['modelSpecificEvidence']['referenceScoreCeiling']=940000
        self.assertFalse(bound_rows(report,**options))
        c['models']['V1']['modelSpecificEvidence'].pop('referenceScoreCeiling')
        report['fusion']['decisions'][r['canonicalChartId']]['Full Model']['confidence']='Low'
        self.assertFalse(bound_rows(report,**options))
