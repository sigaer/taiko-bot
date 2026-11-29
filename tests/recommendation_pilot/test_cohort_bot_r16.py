"""Private bundle and text bridge checks, using only synthetic inputs."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot import cohort_bot_r16 as bridge
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from test_actionability_r11 import score_fixture


def fake_models(rows, *, r13_rows=None, **kwargs):
    return dict(models={name: deepcopy(r13_rows if name == 'R13' and r13_rows is not None else rows)
                        for name in ('M0', 'M1', 'M2', 'M3', 'R13')}, audit={})


class CohortBotR16Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'bundle.json'
        self.now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        self.row = dict(song_id=1, level=4, title='Synthetic bridge', score=800000, target_score=950000)
        self.current = {'synthetic': True}
        self.request = bridge.parse_cohort_request('试点 R1.6 M2 综合')
        self.entry = dict(baselineHash=digest([self.row]), r13Rows=[self.row], candidatePool=[self.row],
                          evidenceByChart={}, technicalByChart={}, personalByChart={}, metadataByChart={})
        self.bundle = dict(schema=bridge.SCHEMA, currentFingerprint=digest(self.current),
                           catalogRevision='synthetic', generatedAt=self.now.isoformat(), modes={'six:rating': self.entry})
        self.model_call = self.enterContext(patch.object(bridge, 'run_models_r16', side_effect=fake_models))

    def run_bundle(self):
        self.path.write_text(json.dumps(self.bundle))
        return bridge.prepare_cohort([self.row], current=self.current, catalog_revision='synthetic',
                                     request=self.request, bundle_path=self.path, as_of=self.now)

    def test_exact_binding_passes_full_pool_and_separate_evidence(self):
        before = deepcopy(self.bundle)
        result, status, refs = self.run_bundle()
        self.assertEqual(status, 'R16_BOUND')
        self.assertEqual(result['models']['M0'], [self.row])
        kwargs = self.model_call.call_args.kwargs
        for key, field in [('candidate_pool', 'candidatePool'), ('personal_by_chart', 'personalByChart'),
                           ('metadata_by_chart', 'metadataByChart'), ('technical_by_chart', 'technicalByChart')]:
            self.assertEqual(kwargs[key], self.entry[field])
        self.assertEqual(self.bundle, before)

    def test_binding_changes_fall_back_without_new_candidates(self):
        for field, value in [('currentFingerprint', 'changed'), ('catalogRevision', 'changed'),
                             ('generatedAt', (self.now - timedelta(days=31)).isoformat())]:
            previous = self.bundle[field]
            self.bundle[field] = value
            result, status, refs = self.run_bundle()
            self.assertNotEqual(status, 'R16_BOUND')
            self.assertEqual(result['models']['M3'], [self.row])
            self.assertEqual(refs, {})
            self.bundle[field] = previous
        self.entry['baselineHash'] = 'changed'
        self.assertEqual(self.run_bundle()[1], 'R16_CANDIDATES_CHANGED')
        self.assertEqual(self.model_call.call_count, 0)

    def test_malformed_context_and_no_bundle_fall_back(self):
        self.entry['personalByChart'] = []
        self.assertEqual(self.run_bundle()[1], 'R16_CONTEXT_INVALID')
        result, status, _ = bridge.prepare_cohort([self.row], current=self.current,
            catalog_revision='synthetic', request=self.request, as_of=self.now)
        text = bridge.render_cohort(result, self.request, status=status)
        self.assertIn('完整回退 M0', text)
        self.assertEqual(self.model_call.call_count, 0)

    def test_namespace_modes_and_feedback_are_preserved(self):
        for model in ('M0', 'M1', 'M2', 'M3', 'R1.3'):
            request = bridge.parse_cohort_request(f'试点 R1.6 {model} 专项 体力 第2页')
            self.assertEqual(request.model, 'R13' if model == 'R1.3' else model)
            self.assertEqual((request.basis, request.page), ('stamina', 2))
        with self.assertRaises(ValueError):
            bridge.parse_cohort_request('试点 R1.5 M1 综合')
        result, status, refs = self.run_bundle()
        text = bridge.render_cohort(result, self.request, status=status, references=refs, token='synthetic')
        for expected in ('反馈 synthetic', '暂时不想练', '至少50%', '个人目标判断 unknown'):
            self.assertIn(expected, text)

    def test_context_and_daily_suggestion_are_separate_from_original_goal(self):
        row = dict(self.row, targetContextR16=dict(
            currentPosition={'band':'below_q25'}, targetPosition={'band':'above_q75'}, signedGap=150000,
            personalAssessment='too_high', originalTargetScore=950000,
            calibration={'suggestedTargetScore':870000, 'practiceGap':70000, 'direction':'lower'}))
        result = fake_models([row])
        before = deepcopy(result)
        text = bridge.render_cohort(result, self.request, status='R16_BOUND')
        for expected in ('目标：950000', 'PB 位置 低于 Q25', '原目标位置 高于 Q75',
                         '个人目标判断：过高', '可选日常目标：870000', 'Bot 原目标 950000 保留'):
            self.assertIn(expected, text)
        ranking_request = bridge.parse_cohort_request('试点 R1.6 M1 综合')
        ranking_text = bridge.render_cohort(result, ranking_request, status='R16_BOUND')
        self.assertIn('个人目标判断：过高', ranking_text)
        self.assertNotIn('可选日常目标', ranking_text)
        self.assertEqual(result, before)

    def test_pagination_uses_completed_order_and_unknown_is_not_low_or_high(self):
        rows = [dict(self.row, song_id=i, title=f'Synthetic {i}', targetContextR16=dict(
            personalAssessment='unknown', currentPosition={'band':'within_iqr'},
            targetPosition={'band':'above_q75'}, signedGap=150000)) for i in range(6, 0, -1)]
        request = bridge.parse_cohort_request('试点 R1.6 M1 综合 第2页')
        text = bridge.render_cohort(fake_models(rows), request, status='R16_BOUND')
        self.assertIn('6. Synthetic 1', text)
        self.assertNotIn('Synthetic 6', text)
        self.assertIn('个人目标判断：unknown', text)
        self.assertNotIn('个人目标判断：过高', text)
        self.assertIn('Ready-Now 0首', text)

    def test_priority_membership_uses_daily_action_and_rechecks_each_page(self):
        rows = [dict(self.row, song_id=i, title=f'Synthetic {i}',
                     target_score={2: 960000, 3: 970000, 6: 970000}.get(i, 1100000))
                for i in range(1, 7)]
        rows[0]['cohortDiscoveryR15'] = {'role': 'ordinary_reference'}
        priority = []
        for song, score in [(1, 950000), (2, 960000), (3, 970000), (6, 970000)]:
            action, evidence, now = score_fixture()
            action.update(canonicalChartId=f'song:{song}:course:4', target_score=score)
            action['targetHash'] = target_hash(action)
            evidence['scope']['canonicalChartId'] = action['canonicalChartId']
            evidence['prediction']['canonicalChartId'] = action['canonicalChartId']
            candidate = dict(rows[song - 1], action=action, actionability=evaluate(action, evidence, as_of=now),
                             familyId=f'synthetic-family-{song}', target_score=score)
            if song == 1:
                candidate.update(actionRole='separate_daily_calibration', originalTargetScore=1100000)
            priority.append(candidate)
        self.assertEqual([item['actionability']['readiness'] for item in priority],
                         ['ready_now', 'ready_now', 'reasonable_stretch', 'reasonable_stretch'])
        result = fake_models(rows)
        result['audit'] = {'M2': {'priority': priority}}
        text = bridge.render_cohort(result, self.request, status='R16_BOUND')
        self.assertIn('目标：1100000', text)
        self.assertIn('A · 第1项：日常目标 950000（Bot 原目标 1100000 保留）；Ready-Now', text)
        self.assertIn('A · 第3项：原目标 970000；Reasonable-Stretch', text)
        self.assertIn('A 优先尝试：3首，Ready-Now 2首', text)
        self.assertIn('不代表已验证的训练替代或 Ready-Now', text)
        page2 = bridge.parse_cohort_request('试点 R1.6 M2 综合 第2页')
        text = bridge.render_cohort(result, page2, status='R16_BOUND')
        self.assertIn('A 优先尝试：0首，Ready-Now 0首', text)
        self.assertNotIn('A · 第6项', text)
