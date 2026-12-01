"""R1.2 opt-in routing and exact private binding, using only synthetic inputs."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot import refinement_bot as bridge
from taiko_bot.recommendation_pilot.feedback import FeedbackStore
import test_host as host_fixtures
from fixtures import model_rows


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'bundle.json'
        self.now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        self.rows = model_rows()
        self.current = {'songs': [], 'profile': {'snapshot': 'synthetic'}}
        self.request = bridge.parse_refinement_request('试点 R1.2 C 综合')
        self.context = {'feedback': {'interest': 'willing'}}
        self.bundle = {'schema': bridge.SCHEMA, 'currentFingerprint': bridge.digest(self.current),
            'catalogRevision': 'synthetic-revision', 'knownAt': self.now.isoformat(),
            'contexts': {'six:rating': {bridge.digest(self.rows[0]): self.context}}}

    def load(self):
        self.path.write_text(json.dumps(self.bundle))
        return bridge.load_contexts(self.path, current=self.current,
            catalog_revision='synthetic-revision', request=self.request, rows=self.rows, as_of=self.now)

    def test_exact_player_chart_action_and_mode_binding(self):
        contexts, status = self.load()
        self.assertEqual(status, 'EXACT_FEEDBACK_BOUND')
        self.assertEqual(contexts, {bridge.digest(self.rows[0]): self.context})
        self.rows[0]['target_score'] += 1
        self.assertEqual(self.load(), ({}, 'EXACT_FEEDBACK_UNAVAILABLE'))
        self.rows = model_rows()
        self.request = bridge.parse_refinement_request('试点 R1.2 C 冲分 极')
        self.assertEqual(self.load(), ({}, 'EXACT_FEEDBACK_UNAVAILABLE'))

    def test_player_fingerprint_mismatch_and_catalog_mismatch(self):
        self.current['profile']['snapshot'] = 'different-player-or-snapshot'
        self.assertEqual(self.load(), ({}, 'PLAYER_SNAPSHOT_MISMATCH'))
        self.bundle['currentFingerprint'] = bridge.digest(self.current)
        self.bundle['catalogRevision'] = 'old-catalog'
        self.assertEqual(self.load(), ({}, 'CATALOG_REVISION_MISMATCH'))

    def test_stale_future_and_naive_feedback_rejected(self):
        for known in (self.now - timedelta(days=31), self.now + timedelta(seconds=1), self.now.replace(tzinfo=None)):
            self.bundle['knownAt'] = known.isoformat()
            self.assertEqual(self.load(), ({}, 'BUNDLE_TIME_INVALID'))

    def test_bounded_and_malformed_bundle_abstains(self):
        self.path.write_bytes(b'x' * (2 * 1024 * 1024 + 1))
        kw = dict(current=self.current, catalog_revision='synthetic-revision',
                  request=self.request, rows=self.rows, as_of=self.now)
        self.assertEqual(bridge.load_contexts(self.path, **kw), ({}, 'BUNDLE_TOO_LARGE'))
        self.path.write_text('{}')
        self.assertEqual(bridge.load_contexts(self.path, **kw), ({}, 'BUNDLE_SCHEMA_MISMATCH'))
        self.bundle['contexts'] = None
        self.assertEqual(self.load(), ({}, 'BUNDLE_INVALID'))

    def test_namespace_alias_modes_and_pages(self):
        for suffix in ('综合', '冲分 紫雅', '皇冠 DF', '专项 体力', '自由探索'):
            for model in ('A', 'B', 'C'):
                a = bridge.parse_refinement_request(f'试点 R1.2 {model} {suffix} 第2页')
                b = bridge.parse_refinement_request(f'试点 R1.2-{model} {suffix} 第2页')
                self.assertEqual(a, b)
                self.assertEqual(a.page, 2)
        with self.assertRaises(ValueError):
            bridge.parse_refinement_request('试点 R1.2 M3 综合')

    def test_effective_model_and_private_notes_not_retained(self):
        row = deepcopy(self.rows[0])
        row['refinement'] = {'version': 'bot-r1.2', 'effectiveModel': 'R1.2-C',
            'signals': {'interest': {'status': 'limited', 'value': 'PRIVATE NOTE', 'notes': 'PRIVATE NOTE'}},
            'evidenceRefs': ['synthetic-evidence'],
            'decision': {'priority': 'deprioritized', 'readiness': 'not_actionable'}}
        store = FeedbackStore(Path(self.tmp.name) / 'store')
        token = store.create('synthetic-actor', 'synthetic-principal', [row], model='R1.2-C',
            mode='综合', revision='synthetic', experiment_version='bot-r1.2')
        for choice in ('想试试', '目标太高', '目标太低', '不喜欢歌曲', '暂时不想练'):
            store.record('synthetic-actor', 'synthetic-principal', token, 1, choice)
        with sqlite3.connect(store.path) as db:
            saved = db.execute('SELECT context FROM events').fetchone()[0]
        self.assertNotIn('PRIVATE NOTE', saved)
        self.assertEqual(json.loads(saved)['effectiveModel'], 'R1.2-C')
        text = bridge.render_refinement([row], self.request, token=token)
        self.assertIn('Cohort unavailable', text)
        self.assertIn('降低优先级', text)
        self.assertNotIn('本次使用 M0', text)
        self.assertIn('A 优先尝试：0首', text)

    def test_verified_cohort_renderer_uses_refinement_evidence(self):
        from test_cohort_evidence_r12 import verified_fixture
        from taiko_bot.recommendation_pilot.cohort_evidence_r12 import evaluate_cohort
        row, args = verified_fixture()
        row['refinement'] = {'signals': {'cohort': evaluate_cohort(row, **args)},
                             'decision': {'priority': 'normal', 'readiness': 'not_actionable'}}
        text = bridge.render_refinement([row], self.request)
        self.assertIn('Q25 850000 / Q50 900000 / Q75 950000', text)
        self.assertIn('当前 PB：低于 Q25', text)
        self.assertIn('原目标：高于 Q75', text)
        self.assertIn('中位数不确定区间', text)
        self.assertIn('synthetic-contract-review', text)
        self.assertIn('达到目标者的 Rating 分布：unavailable', text)
        self.assertNotIn('Cohort unavailable', text)
        self.assertNotIn('本次使用 M0', text)

    def test_empty_refinement_and_owner_opinions_are_explained(self):
        text = bridge.render_refinement([], self.request)
        self.assertIn('R1.2 未保留候选；不代表原算法没有候选', text)
        self.assertNotIn('现有算法未返回符合条件的候选', text)
        row = deepcopy(self.rows[0])
        row['refinement'] = {'signals': {
            'reachability': {'status': 'supported', 'reasonCodes': ['OWNER_ACTION_PLAUSIBLE_NOT_PREDICTED']},
            'trainingValue': {'status': 'supported', 'reasonCodes': ['OWNER_TRAINING_VALUE_SUPPORTED']}},
            'decision': {'priority': 'normal', 'readiness': 'not_actionable'}}
        text = bridge.render_refinement([row], self.request)
        self.assertIn('目标可达性：有证据支持（人工意见，非预测）', text)
        self.assertIn('训练价值：有证据支持（人工意见，非预测）', text)
        self.assertIn('A 优先尝试：0首', text)

    def test_prepare_refinement_rejects_malformed_nested_context(self):
        from test_decision_r12 import fixture
        row, original, now = fixture()
        for field, value in (('identity', None), ('chartIdentity', []),
                             ('cohortArguments', {'unexpectedKey': True})):
            context = dict(deepcopy(original), **{field: value})
            self.bundle['contexts'] = {'six:rating': {bridge.digest(row): context}}
            self.bundle['knownAt'] = now.isoformat()
            self.path.write_text(json.dumps(self.bundle))
            compared, _ = bridge.prepare_refinement([row], current=self.current,
                catalog_revision='synthetic-revision', request=self.request,
                bundle_path=self.path, as_of=now)
            with self.subTest(field=field):
                self.assertTrue(all(rows == [row] for rows in compared.values()))


class RefinedHostTests(unittest.TestCase):
    setUp = host_fixtures.HostTests.setUp
    call = host_fixtures.HostTests.call
    verify = host_fixtures.HostTests.verify

    def test_text_command_routes_existing_five_modes_and_feedback(self):
        def prepared(rows, **kwargs):
            return {key: deepcopy(rows) for key in ('M0', 'R1.2-A', 'R1.2-B', 'R1.2-C')}, 'PRIVATE_FEEDBACK_UNAVAILABLE'
        with patch.object(bridge, 'prepare_refinement', side_effect=prepared) as call:
            for mode in ('综合', '冲分 极', '皇冠 FC', '专项 体力', '自由探索'):
                text = self.call(f'试点 R1.2 C {mode}')
                self.assertIn('推荐试点 R1.2-C', text)
                self.assertIn('Cohort unavailable', text)
            self.assertEqual(call.call_count, 5)
        token = text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.assertIn('不会据此修改六维', self.call(f'反馈 {token} 1 想试试'))
        with sqlite3.connect(self.root / 'storage/recommendation-pilot/feedback.sqlite3') as db:
            context = json.loads(db.execute('SELECT context FROM events').fetchone()[0])
        self.assertEqual(context['experimentVersion'], 'bot-r1.2')
        self.assertEqual(context['effectiveModel'], 'M0')

    def test_opt_in_gate_keeps_production_default_untouched(self):
        with patch.dict(os.environ, {'TAIKO_RECOMMENDATION_PILOT': '0'}), \
             patch.object(bridge, 'prepare_refinement') as prepare:
            self.assertIn('尚未启用', self.call('试点 R1.2 C 综合'))
            prepare.assert_not_called()
        self.assertFalse((self.root / 'storage').exists())
