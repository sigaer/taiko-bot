"""Cross-module pilot + real authorized handler routing with synthetic host ports."""
import asyncio
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot import host
from taiko_bot.recommendation_pilot.cohort import catalog_revision
from fixtures import aggregate, model_rows, catalog, records


class HostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'songs').mkdir()
        self.paths = {}
        for name in ('rating_structured_with_ids.json', 'song_data.json', 'taiko_goku_onis.json'):
            path = self.root / 'songs' / name; path.write_text('{}'); self.paths[name] = path
        self.calculator = SimpleNamespace(
            compute_recommendations_from_records=lambda *a, **k: model_rows(),
            compute_all_from_userdata_records=lambda *a, **k: [SimpleNamespace(AI_rating=10)])
        self.targets = SimpleNamespace(BASE=self.root, RATING_PATH=self.paths['rating_structured_with_ids.json'],
            compute_target_recommendations_from_userdata=lambda *a, **k: SimpleNamespace(rows=model_rows()))
        self.verified = 0
        self.settings = ModuleType('taiko_bot.settings')
        self.settings.get_settings = lambda: SimpleNamespace(storage_dir=self.root / 'storage')
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(sys.modules, {'taiko_bot.settings': self.settings}))
        self.stack.enter_context(patch.dict(os.environ, {'TAIKO_RECOMMENDATION_PILOT': '1', 'TAIKO_COHORT_ARTIFACT': ''}))
        self.stack.enter_context(patch.object(host, 'import_module', side_effect=lambda name: self.calculator if name.endswith('score_calculator') else self.targets))

    def verify(self): self.verified += 1
    def call(self, text, **kw):
        return host.handle(text, actor='a', principal='p', current={'songs': []},
                           profile=kw.get('profile', 'center'), verify=self.verify)

    def test_opt_in_gate_does_not_read_data_or_create_store(self):
        with patch.dict(os.environ, {'TAIKO_RECOMMENDATION_PILOT': '0'}):
            self.assertIn('尚未启用', self.call('试点 M2 综合'))
        self.assertFalse((self.root / 'storage').exists())
        self.assertIn('仅支持中心', self.call('试点 M2 综合', profile='client'))

    def test_pb_explicit_entry_does_not_create_feedback_store(self):
        with patch.dict(os.environ, {'TAIKO_R173_PB_BUNDLE': ''}):
            self.assertIn('PB提升推荐尚无', self.call('试点 R1.7.3 M2 PB'))
        self.assertFalse((self.root / 'storage').exists())
        with patch.dict(os.environ, {'TAIKO_R18_PB_BUNDLE': ''}):
            self.assertIn('候选尚无', self.call('试点 R1.8 Full PB'))
        self.assertFalse((self.root / 'storage').exists())

    def test_real_adapter_models_text_feedback_roundtrip(self):
        data = aggregate(); data['catalogRevision'] = catalog_revision(self.paths)
        artifact = self.root / 'aggregate.json'; artifact.write_text(json.dumps(data))
        with patch.dict(os.environ, {'TAIKO_COHORT_ARTIFACT': str(artifact)}):
            text = self.call('试点 M3 冲分 紫雅')
        self.assertIn('可选阶段练习目标：950000', text)
        self.assertIn('群体 PB', text)
        token = text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.assertIn('不会据此修改六维', self.call(f'反馈 {token} 1 目标太高'))
        self.assertEqual(self.verified, 2)

    def test_bad_artifact_falls_back_without_changing_candidates(self):
        artifact = self.root / 'bad.json'; artifact.write_text('{"playerId":"forbidden"}')
        with patch.dict(os.environ, {'TAIKO_COHORT_ARTIFACT': str(artifact)}):
            text = self.call('试点 M2 冲分 紫雅')
        self.assertIn('本次使用 M0', text)
        self.assertLess(text.index('Synthetic 21'), text.index('Synthetic 22'))

    def test_r11_namespace_exact_fallback_and_feedback_version(self):
        from sakura_taiko_core.recommendation.candidates import build_all_stats_from_records
        self.calculator.build_all_stats_from_records = lambda *a: build_all_stats_from_records(records(), catalog(), default_ids={})
        self.calculator.identity_inputs = lambda: ({}, {})
        data = aggregate(); data['catalogRevision'] = catalog_revision(self.paths)
        artifact = self.root / 'aggregate.json'; artifact.write_text(json.dumps(data))
        with patch.dict(os.environ, {'TAIKO_COHORT_ARTIFACT': str(artifact)}):
            text = self.call('试点 R1.1 M3 冲分 紫雅')
        self.assertIn('本次使用 M0', text)
        self.assertIn('A 优先尝试：0首', text)
        self.assertIn('推荐试点 R1.1 M3', text)
        self.assertLess(text.index('Synthetic 21'), text.index('Synthetic 22'))
        token = text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.call(f'反馈 {token} 1 想试试')
        import sqlite3
        with sqlite3.connect(self.root / 'storage/recommendation-pilot/feedback.sqlite3') as db:
            event = json.loads(db.execute('SELECT context FROM events').fetchone()[0])
        self.assertEqual(event['experimentVersion'], 'bot-r1.1')
        self.assertEqual(event['effectiveModel'], 'M0')
        self.assertNotIn('score', event)

    def test_authorization_loss_prevents_session(self):
        def denied(): raise PermissionError('revoked')
        with self.assertRaises(PermissionError):
            host.handle('试点 M0 综合', actor='a', principal='p', current={'songs': []}, profile='center', verify=denied)
        import sqlite3
        with sqlite3.connect(self.root / 'storage/recommendation-pilot/feedback.sqlite3') as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 0)

    def test_r16_explicit_namespace_and_feedback_version(self):
        with patch.dict(os.environ, {'TAIKO_RECOMMENDATION_PILOT': '0'}):
            self.assertIn('尚未启用', self.call('试点 R1.6 M1 综合'))
        with patch.dict(os.environ, {'TAIKO_R16_COHORT_BUNDLE': ''}):
            text = self.call('试点 R1.6 M1 综合')
        self.assertIn('R16_BUNDLE_UNAVAILABLE', text)
        self.assertIn('完整回退 M0', text)
        token = text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        self.assertIn('不会据此修改六维', self.call(f'反馈 {token} 1 想试试'))
        import sqlite3
        with sqlite3.connect(self.root / 'storage/recommendation-pilot/feedback.sqlite3') as db:
            event = json.loads(db.execute('SELECT context FROM events').fetchone()[0])
        self.assertEqual(event['experimentVersion'], 'bot-r1.6')

    def test_catalog_change_discards_result(self):
        def compute(*args, **kwargs):
            self.paths['song_data.json'].write_text('{"changed":true}')
            return model_rows()
        self.calculator.compute_recommendations_from_records = compute
        self.assertIn('曲库正在更新', self.call('试点 M0 综合'))


class HandlerTests(unittest.TestCase):
    def test_existing_default_path_and_opt_in_authorized_route(self):
        import taiko_bot.runtime.player
        root = Path(__file__).resolve().parents[2]
        delivery, verified, pilot_calls, default_calls = [], [], [], []
        matcher = SimpleNamespace(handle=lambda: lambda f: f)
        nb = ModuleType('nonebot'); nb.on_regex = lambda *a, **k: matcher
        nb.logger = SimpleNamespace(warning=lambda *a: None)
        adapter = ModuleType('nonebot.adapters'); adapter.Event = object
        matchermod = ModuleType('nonebot.matcher'); matchermod.Matcher = object
        entry = ModuleType('taiko_bot.runtime.player.entry'); entry.profile = lambda: 'center'
        entry.feature_on = lambda _: None
        class Denied(Exception): pass
        class Unavailable(Exception): pass
        entry.TinfoDenied = Denied; entry.TinfoUnavailable = Unavailable; entry.MergedBindError = Unavailable
        private = SimpleNamespace(current={'songs':[]}, current_failure=None,
                                  authorized_target=SimpleNamespace(user_id='p'))
        provider = SimpleNamespace(prepare=lambda *a: private, verify=lambda value: verified.append(value))
        entry.create_provider = lambda: provider
        entry.AuthorizedDelivery = lambda *a: 'authorized-delivery'
        async def finish(dest, event, text): delivery.append((dest, text))
        async def deliver(dest, event, result): delivery.append((dest, result))
        entry.deliver = deliver
        entry.helpers = SimpleNamespace(_normalize_identity_key=lambda x:x, get_identity_key=lambda **k:'a',
            _resolve_requested_identity_key=lambda e:('p',None), extract_plain_text=lambda e:e,
            _finish_text_reply=finish)
        module_name = 'taiko_bot.runtime.player.recommendation'
        patches = {'nonebot':nb, 'nonebot.adapters':adapter, 'nonebot.matcher':matchermod,
                   'taiko_bot.runtime.player.entry':entry}
        # The candidate uses the installed, unchanged Application command DTOs.
        with patch.dict(sys.modules, patches), patch.object(taiko_bot.runtime.player, 'entry', entry, create=True):
            spec = importlib.util.spec_from_file_location(module_name, root / 'taiko_bot/runtime/player/recommendation.py')
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            with patch.object(module, 'parse', side_effect=lambda text: default_calls.append(text) or 'request'), \
                 patch.object(module, 'prepare_result', return_value='prepared'), \
                 patch.object(module, 'execute_recommendation', return_value='old-image'), \
                 patch.object(host, 'handle', side_effect=lambda *a, **kw: pilot_calls.append(kw) or 'pilot-text'):
                asyncio.run(module.taikorec_handle(None, '推荐歌曲 综合'))
                self.assertEqual(default_calls, ['推荐歌曲 综合']); self.assertEqual(delivery[-1][1], 'old-image')
                asyncio.run(module.taikorec_handle(None, '推荐歌曲 试点 M2 综合'))
                self.assertEqual(len(default_calls), 1); self.assertEqual(delivery[-1], ('authorized-delivery', 'pilot-text'))
                self.assertEqual(pilot_calls[0]['actor'], 'a'); self.assertEqual(pilot_calls[0]['principal'], 'p')
                self.assertEqual(len(verified), 4)
            import sqlite3
            with patch.object(host, 'handle', side_effect=sqlite3.OperationalError('synthetic storage failure')):
                asyncio.run(module.taikorec_handle(None, '推荐歌曲 试点 M2 综合'))
                self.assertIn('试点暂不可用', delivery[-1][1])
