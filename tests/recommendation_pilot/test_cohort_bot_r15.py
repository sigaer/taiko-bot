"""Synthetic bridge checks; no private score or review data is embedded."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot import cohort_bot_r15 as bridge
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
import test_host as old_host


def fake_models(rows, *, r13_rows=None, **kwargs):
    return {'models': {model: deepcopy(r13_rows if model == 'R13' and r13_rows is not None else rows)
                       for model in ('M0', 'M1', 'M2', 'M3', 'R13')}, 'audit': {}}


class CohortBotR15Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'bundle.json'
        self.now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        self.row = dict(song_id=1, level=4, title='Synthetic bridge chart', score=800000, target_score=950000)
        self.current = {'synthetic': True}
        self.request = bridge.parse_cohort_request('试点 R1.5 M2 综合')
        self.entry = dict(baselineHash=digest([self.row]), r13Rows=[self.row],
                          r14Models={model: [dict(self.row, title='Frozen R14')] for model in ('M1', 'M2', 'M3')},
                          candidatePool=[self.row, dict(self.row, song_id=2)], evidenceByChart={}, technicalByChart={})
        self.bundle = dict(schema=bridge.SCHEMA, currentFingerprint=digest(self.current),
                           catalogRevision='synthetic', generatedAt=self.now.isoformat(), modes={'six:rating': self.entry})
        self.model_call = self.enterContext(patch.object(bridge, 'run_models_r15', side_effect=fake_models))

    def run_bundle(self):
        self.path.write_text(json.dumps(self.bundle))
        return bridge.prepare_cohort([self.row], current=self.current, catalog_revision='synthetic',
                                     request=self.request, bundle_path=self.path, as_of=self.now)

    def test_current_bound_pool_and_frozen_comparators(self):
        before = deepcopy(self.bundle)
        result, status, refs = self.run_bundle()
        self.assertEqual(status, 'R15_BOUND')
        self.assertEqual(result['models']['M0'], [self.row])
        self.assertEqual(result['models']['R14'], self.entry['r14Models']['M3'])
        self.assertEqual(self.model_call.call_args.kwargs['candidate_pool'], self.entry['candidatePool'])
        self.assertEqual(self.bundle, before)
        result['models']['R14'][0]['title'] = 'mutated copy'
        self.assertEqual(self.entry['r14Models']['M3'][0]['title'], 'Frozen R14')

    def test_changed_inputs_and_local_bundle_age_fall_back(self):
        for field, value in (('currentFingerprint', 'other'), ('catalogRevision', 'other'),
                             ('generatedAt', (self.now - timedelta(days=31)).isoformat())):
            original = self.bundle[field]
            self.bundle[field] = value
            result, status, refs = self.run_bundle()
            self.assertNotEqual(status, 'R15_BOUND')
            self.assertEqual(result['models']['M2'], [self.row])
            self.assertFalse(refs)
            self.bundle[field] = original
        self.entry['baselineHash'] = 'other'
        self.assertEqual(self.run_bundle()[1], 'R15_CANDIDATES_CHANGED')

    def test_invalid_pool_does_not_expand_candidates(self):
        self.entry['candidatePool'] = [None]
        result, status, _ = self.run_bundle()
        self.assertEqual(status, 'R15_CONTEXT_INVALID')
        self.assertEqual(result['models']['M3'], [self.row])
        self.assertEqual(self.model_call.call_count, 0)

    def test_all_comparators_modes_and_existing_feedback_text(self):
        for model, internal in [('M0', 'M0'), ('M1', 'M1'), ('M2', 'M2'), ('M3', 'M3'),
                                ('R1.3', 'R13'), ('R1.4', 'R14')]:
            request = bridge.parse_cohort_request(f'试点 R1.5 {model} 专项 体力 第2页')
            self.assertEqual((request.model, request.basis, request.page), (internal, 'stamina', 2))
        with self.assertRaises(ValueError):
            bridge.parse_cohort_request('试点 R1.4 M1 综合')
        result, status, _ = self.run_bundle()
        text = bridge.render_cohort(result, self.request, status=status, token='synthetic-session')
        self.assertIn('Cohort unavailable', text)
        self.assertIn('反馈 synthetic-session', text)
        self.assertIn('暂时不想练', text)
        self.assertIn('至少50%', text)

    def test_observed_reference_labels_and_pagination_after_ranking(self):
        rows = [dict(self.row, song_id=index, title=f'Synthetic {index}') for index in range(6, 0, -1)]
        result = fake_models(rows)
        request = bridge.parse_cohort_request('试点 R1.5 M1 综合 第2页')
        reference = dict(status='available', grade='Limited', distribution=dict(
            q25=850000, q50=900000, q75=920000, iqr=70000, distinctPlayerCount=50, effectiveSampleSize=42,
            botRating=10.4, ratingCenter=10.3, ratingDistance=0.1, bandwidth=1.0,
            sourceRevision='synthetic-source', snapshotRevision='synthetic-snapshot', asOf='2026-11-22T19:00:00',
            agentChartRevision='agent-revision', chartRevision='different-bot-revision'))
        text = bridge.render_cohort(result, request, status='R15_BOUND', references={'song:1:course:4': reference})
        self.assertIn('6. Synthetic 1', text)
        self.assertNotIn('Synthetic 6', text)
        for label in ('当前 Bot Rating 10.4', '源中心 10.3', '距离 0.1 / 带宽 1.0', 'IQR 70000',
                      'PB 低于 Q25', '原目标 高于 Q75', '原始观测', '未重新匹配玩家', '源时区未知',
                      'agent-revision', 'different-bot-revision', 'Ready-Now 0首'):
            self.assertIn(label, text)
        self.assertNotIn('旧定数', text)
        self.assertNotIn('本次使用 M0', text)

    def test_frozen_r14_and_fallback_are_not_mislabelled_as_r15_evidence(self):
        result, status, _ = self.run_bundle()
        request = bridge.parse_cohort_request('试点 R1.5 R1.4 综合')
        text = bridge.render_cohort(result, request, status=status)
        self.assertIn('冻结的 R1.4 M3 输出对照', text)
        fallback, status, _ = bridge.prepare_cohort([self.row], current=self.current, catalog_revision='synthetic',
                                                   request=request, as_of=self.now)
        text = bridge.render_cohort(fallback, request, status=status)
        self.assertIn('完整回退 M0', text)

    def test_new_reference_is_not_presented_as_verified_training(self):
        result=fake_models([dict(self.row,cohortDiscoveryR15={'role':'ordinary_reference'})])
        text=bridge.render_cohort(result,self.request,status='R15_BOUND')
        self.assertIn('不代表已验证的训练替代或 Ready-Now',text)


class CohortHostR15Tests(unittest.TestCase):
    setUp = old_host.HostTests.setUp
    call = old_host.HostTests.call
    verify = old_host.HostTests.verify

    def test_explicit_opt_in_and_existing_feedback(self):
        with patch.dict(os.environ, {'TAIKO_RECOMMENDATION_PILOT': '0'}):
            self.assertIn('尚未启用', self.call('试点 R1.5 M1 综合'))
        with patch.dict(os.environ, {'TAIKO_R15_COHORT_BUNDLE': ''}):
            text = self.call('试点 R1.5 M1 综合')
        self.assertIn('R15_BUNDLE_UNAVAILABLE', text)
        token = text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.assertIn('不会据此修改六维', self.call(f'反馈 {token} 1 想试试'))
