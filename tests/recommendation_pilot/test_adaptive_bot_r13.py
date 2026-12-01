from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.recommendation_pilot import adaptive_bot_r13 as bridge
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from test_adaptive_discovery_r13 import fixture
import test_host as old_host


class AdaptiveBotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'bundle.json'
        self.original,self.context,self.row,self.candidate,self.player,self.now=fixture()
        self.current={'songs':[],'synthetic':'current'}
        self.request=bridge.parse_adaptive_request('试点 R1.3 专项 体力')
        self.bundle=dict(schema=bridge.SCHEMA,currentFingerprint=digest(self.current),
            catalogRevision='catalog-1',knownAt=self.now.isoformat(),
            r12Contexts={'six:stamina':{digest(self.original):self.context}},
            candidateContexts={'six:stamina':{digest(self.row):self.candidate}},
            playerEvidence={'six:stamina':self.player})

    def prepare(self):
        self.path.write_text(json.dumps(self.bundle))
        return bridge.prepare_adaptive([self.original],current=self.current,
            catalog_revision='catalog-1',request=self.request,bundle_path=self.path,
            candidate_pool=lambda:[self.row],as_of=self.now)

    def test_real_bridge_selects_and_renders_independent_replacement(self):
        result,status=self.prepare()
        self.assertEqual(status,'DISCOVERY_BOUND')
        self.assertEqual(result['discovery']['replacements'],1)
        text=bridge.render_adaptive(result,self.request,token='synthetic-token')
        self.assertIn('Synthetic independent alternative',text)
        self.assertIn('接纳1个',text)
        self.assertIn('Ready-Now 1首',text)
        self.assertIn('反馈',text)

    def test_missing_revision_stale_or_other_snapshot_cannot_activate(self):
        for change in ({'currentFingerprint':'other'},{'catalogRevision':'changed'},
                       {'knownAt':(self.now-timedelta(days=31)).isoformat()},
                       {'knownAt':(self.now+timedelta(seconds=1)).isoformat()},
                       {'candidateContexts':[]}):
            before=deepcopy(self.bundle);self.bundle.update(change)
            result,status=self.prepare()
            self.assertNotEqual(status,'DISCOVERY_BOUND')
            self.assertEqual(result['models']['M0'],[self.original])
            self.assertEqual(result['models']['R1.3'],[self.original])
            self.bundle=before

    def test_models_modes_pages_and_no_new_interaction_contract(self):
        for model in ('M0','R1.2','R1.3'):
            for mode in ('综合','冲分 极','皇冠 FC','专项 体力','自由探索'):
                request=bridge.parse_adaptive_request(f'试点 R1.3 {model} {mode} 第2页')
                self.assertEqual(request.model,model);self.assertEqual(request.page,2)
        with self.assertRaises(ValueError):bridge.parse_adaptive_request('试点 R1.3 学习偏好')

    def test_invalid_mode_context_keeps_existing_r12_fallback(self):
        r12_path=Path(self.tmp.name)/'r12.json'
        r12_path.write_text(json.dumps(dict(schema='bot-r1.2-feedback-bundle/1',
            currentFingerprint=digest(self.current),catalogRevision='catalog-1',
            knownAt=self.now.isoformat(),contexts=self.bundle['r12Contexts'])))
        self.bundle['r12Contexts']={'six:stamina':[]}
        self.path.write_text(json.dumps(self.bundle))
        result,status=bridge.prepare_adaptive([self.original],current=self.current,
            catalog_revision='catalog-1',request=self.request,bundle_path=self.path,
            r12_bundle_path=r12_path,candidate_pool=lambda:[self.row],as_of=self.now)
        self.assertNotEqual(status,'DISCOVERY_BOUND')
        self.assertEqual(result['models']['M0'],[self.original])
        self.assertEqual(result['models']['R1.2'],[])
        self.assertEqual(result['models']['R1.3'],[])


class AdaptiveHostTests(unittest.TestCase):
    setUp=old_host.HostTests.setUp
    call=old_host.HostTests.call
    verify=old_host.HostTests.verify

    def test_opt_in_only_and_old_feedback_with_r13_version(self):
        with patch.dict(os.environ,{'TAIKO_RECOMMENDATION_PILOT':'0'}):
            self.assertIn('尚未启用',self.call('试点 R1.3 专项 体力'))
        self.assertFalse((self.root/'storage').exists())
        with patch.dict(os.environ,{'TAIKO_R13_DISCOVERY_BUNDLE':'','TAIKO_R12_REVIEW_BUNDLE':''}):
            text=self.call('试点 R1.3 专项 体力')
        self.assertIn('接纳0个',text)
        token=text.split('反馈：推荐歌曲 反馈 ')[1].split()[0]
        for choice in ('想试试','目标太高','目标太低','不喜欢歌曲','暂时不想练'):
            self.assertIn('不会据此修改六维',self.call(f'反馈 {token} 1 {choice}'))
        with sqlite3.connect(self.root/'storage/recommendation-pilot/feedback.sqlite3') as db:
            context=json.loads(db.execute('SELECT context FROM events').fetchone()[0])
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(context['experimentVersion'],'bot-r1.3')
        self.assertEqual(tables,{'sessions','events'})
