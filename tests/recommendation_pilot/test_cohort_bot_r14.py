from datetime import timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from taiko_bot.recommendation_pilot import cohort_bot_r14 as bridge
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from test_cohort_models_r14 import fixture
import test_host as old_host


class CohortBotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'bundle.json'
        self.row,self.context,self.ref,self.now=fixture()
        self.current={'synthetic':True};self.request=bridge.parse_cohort_request('试点 R1.4 M2 综合')
        self.bundle=dict(schema=bridge.SCHEMA,currentFingerprint=digest(self.current),catalogRevision='synthetic-catalog',
            generatedAt=self.now.isoformat(),modes={'six:rating':dict(baselineHash=digest([self.row]),r13Rows=[self.row],
            evidenceByChart={'song:1:course:4':self.ref},personalContexts={'song:1:course:4':self.context})})

    def run_bundle(self):
        self.path.write_text(json.dumps(self.bundle))
        return bridge.prepare_cohort([self.row],current=self.current,catalog_revision='synthetic-catalog',
            request=self.request,bundle_path=self.path,as_of=self.now)

    def test_real_bridge_uses_only_bound_evidence(self):
        result,status,_=self.run_bundle()
        self.assertEqual(status,'R14_BOUND');self.assertEqual(result['audit']['M2']['targetsChanged'],1)
        self.assertEqual(result['models']['M0'],[self.row])

    def test_changed_snapshot_catalog_candidates_or_time_falls_back(self):
        for field,value in (('currentFingerprint','bad'),('catalogRevision','bad'),
                            ('generatedAt',(self.now-timedelta(days=31)).isoformat())):
            old=self.bundle[field];self.bundle[field]=value
            result,status,_=self.run_bundle()
            self.assertNotEqual(status,'R14_BOUND');self.assertEqual(result['models']['M2'],[self.row])
            self.bundle[field]=old
        self.bundle['modes']['six:rating']['baselineHash']='bad'
        self.assertEqual(self.run_bundle()[1],'R14_CANDIDATES_CHANGED')

    def test_command_modes_and_unknown_distribution_rendering(self):
        for model in ('M0','M1','M2','M3','R1.3'):
            request=bridge.parse_cohort_request(f'试点 R1.4 {model} 专项 体力 第2页')
            self.assertEqual(request.page,2)
        result,status,_=self.run_bundle()
        text=bridge.render_cohort(result,self.request,status=status,references={'song:1:course:4':None})
        self.assertIn('Cohort unavailable',text)
        self.assertIn('至少50%',text)

    def test_observed_quantiles_and_estimated_coordinate_are_labelled_separately(self):
        result,status,_=self.run_bundle()
        self.ref['distribution'].update(ratingMappingEstimated=True,ratingCenter=10,
            distinctPlayerCount=50,effectiveSampleSize=40,asOf='2026-11-22T19:00:00')
        text=bridge.render_cohort(result,self.request,status=status,references={'song:1:course:4':self.ref})
        self.assertIn('Rating 坐标归属 estimated',text)
        self.assertIn('分位数为原始观测',text)
        self.assertIn('未在新 Rating 坐标上重加权',text)


class CohortHostTests(unittest.TestCase):
    setUp=old_host.HostTests.setUp
    call=old_host.HostTests.call
    verify=old_host.HostTests.verify

    def test_explicit_opt_in_and_existing_feedback(self):
        with patch.dict(os.environ,{'TAIKO_RECOMMENDATION_PILOT':'0'}):
            self.assertIn('尚未启用',self.call('试点 R1.4 M1 综合'))
        with patch.dict(os.environ,{'TAIKO_R14_COHORT_BUNDLE':''}):
            text=self.call('试点 R1.4 M1 综合')
        self.assertIn('R14_BUNDLE_UNAVAILABLE',text)
        token=text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.assertIn('不会据此修改六维',self.call(f'反馈 {token} 1 想试试'))
