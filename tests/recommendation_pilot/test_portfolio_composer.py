from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import acceptance, bot, composer
from taiko_bot.portfolio.contracts import (ChartContext, CohortEvidence, EvidenceBundle, ModuleResult,
    PlayerSnapshot, QUOTAS, RecommendationAction, RecommendationLifecycle)


def fixture():
    cohort = CohortEvidence({'source':'local', 'n':3}, {'source':'agent', 'n':7})
    charts = [ChartContext(str(i), str(i), f'曲{i}', 4, 8, 100,
                           {'high_score':100, 'clear_cnt':1}, {}, cohort) for i in range(12)]
    snapshot = PlayerSnapshot('1','fp','catalog','2026-11-30T08:00:00+00:00',charts,{})
    def action(m, n):
        return RecommendationAction(m, str(n), m, '当前','目标','理由',EvidenceBundle('高','个人依据'),
             weak_dimensions=('rhythm',) if m=='specialist' else ())
    pools = {m:[action(m,n) for n in range(12)] for m in QUOTAS}
    return snapshot, pools


def compose(snapshot, pools):
    modules = []
    for name, pool in pools.items():
        def generate(value, n=name, p=pool):
            if value is not snapshot:
                raise AssertionError('mixed snapshot')
            return ModuleResult(n,p)
        modules.append(SimpleNamespace(generate=generate))
    return composer.compose(snapshot, modules)


class ComposerTests(unittest.TestCase):
    def test_independent_slots_and_dedup(self):
        snapshot, pools = fixture()
        pools['flag'][0] = replace(pools['flag'][0], kind='pb')
        pools['pb'].insert(0,pools['pb'][0])
        portfolio = compose(snapshot,pools)
        self.assertEqual(len(portfolio.actions),32)
        self.assertEqual(len(composer.action_cards(portfolio)[1]['goals']),4)
        self.assertEqual(len(portfolio.diagnostics['duplicate_pairs_removed']),2)
        self.assertGreaterEqual(portfolio.diagnostics['modules']['specialist']['weak_charts'],3)

    def test_completed_goal_only_and_shortfall(self):
        snapshot, pools = fixture()
        pools['pb'] = [replace(pools['pb'][0], lifecycle=RecommendationLifecycle('high_score',99))]
        p=compose(snapshot,pools)
        self.assertEqual(p.diagnostics['modules']['pb']['filled'],0)
        self.assertEqual(len(composer.action_cards(p)[0]['goals']),3)
        self.assertEqual(len(p.actions),22)

    def test_higher_crown_completes_lower(self):
        snapshot,pools = fixture()
        chart = replace(snapshot.charts[0],record={'full_combo_cnt':0,'dondaful_combo_cnt':1})
        self.assertTrue(composer.completed(replace(pools['crown'][0],kind='full_combo'),chart))

    def test_frozen_sources(self):
        snapshot,_ = fixture()
        c=snapshot.charts[0]
        with self.assertRaises(TypeError):
            c.record['high_score']=99
        self.assertEqual(c.cohort.local_score['n'],3)
        self.assertEqual(c.cohort.agent_score['n'],7)
        self.assertFalse(c.cohort.crown or c.cohort.flag)

    def test_combined_gates(self):
        rows = [dict(module=m,id=m+str(i)) for m,n in QUOTAS.items() for i in range(n)]
        a = acceptance.metrics(rows)
        self.assertIsNone(a['groups']['A']['rate'])
        verdicts={r['id']:'REJECT' for r in rows}
        for i in [*range(12),*range(20,26)]:
            verdicts[rows[i]['id']]='ACCEPT'
        for group in acceptance.metrics(rows,verdicts)['groups'].values():
            self.assertEqual(group['gate'],'Passed')
        verdicts['pb0']='ADJUST'
        self.assertEqual(acceptance.metrics(rows,verdicts)['groups']['A']['gate'],'Failed')
        verdicts['pb0']='PENDING'
        self.assertEqual(acceptance.metrics(rows,verdicts)['groups']['A']['gate'],'Pending')
        del verdicts['pb0']
        self.assertEqual(acceptance.metrics(rows[1:],verdicts)['groups']['A']['gate'],'Pending')

    def test_views_and_pagination(self):
        snapshot,pools=fixture()
        bundle={'cards':composer.action_cards(compose(snapshot,pools))}
        self.assertIn('曲5 · 鬼 ★8',bot.render(bundle,'pb',2))
        self.assertNotIn('曲0 ·',bot.render(bundle,'pb',2))
        self.assertEqual(len(bundle['cards'][0]['goals']),4)
        self.assertEqual(bot.request_for('推荐歌曲 专项 第2页','推荐歌曲'),('specialist',2))
        with patch.dict('os.environ',{'TAIKO_R20_PORTFOLIO':''}):
            self.assertIsNone(bot.configured_request('推荐歌曲','推荐歌曲','center'))

    def test_per_module_order_survives_card_merge(self):
        snapshot, pools = fixture()
        pools['flag'].reverse()
        bundle = {'cards': composer.action_cards(compose(snapshot,pools))}
        self.assertIn('曲11 ·',bot.render(bundle,'flag',1))
        self.assertNotIn('曲2 ·',bot.render(bundle,'flag',1))

    def test_bot_checks_authorized_binding_and_expiry(self):
        snapshot, pools = fixture()
        cards = composer.action_cards(compose(snapshot,pools))
        current = {'songs':[]}
        private = SimpleNamespace(current_failure=None, authorized_target=SimpleNamespace(user_id='owner'),
            provenance=SimpleNamespace(representation='native-publication',current_view='publication'))
        with TemporaryDirectory() as root:
            songs = Path(root)
            for name in bot.PUBLIC_FILES:
                (songs/name).write_text('catalog')
            bundle = dict(schema=bot.SCHEMA,principal='owner',publication_view='publication',cards=cards,
                          fingerprint=acceptance.digest(current),catalog_revision=bot.catalog_stamp(songs))
            path = songs/'bundle'
            path.write_text(json.dumps(bundle))
            verify_calls = []
            def request():
                return bot.handle(('pb',1),private,current,songs,lambda:verify_calls.append(True),path)
            self.assertIn('曲0 ·',request())
            self.assertEqual(verify_calls,[True,True])
            private.provenance.current_view = 'other'
            self.assertNotIn('曲0 ·',request())
            private.provenance.current_view = 'publication'
            private.authorized_target.user_id = 'different'
            self.assertNotIn('曲0 ·',request())
            private.authorized_target.user_id = 'owner'
            ev = cards[0]['goals'][0]['evidence']
            ev['b4'] = {'policyVersion':'previously-graded'}
            ev['details']['b4ValidUntil'] = '2000-01-01T00:00:00+00:00'
            path.write_text(json.dumps(bundle))
            self.assertEqual('暂时没有合适的目标', request())
            del ev['b4']
            path.write_text(json.dumps(bundle))
            (songs/bot.PUBLIC_FILES[0]).write_text('advanced')
            self.assertNotIn('曲0 ·',request())

    def test_review_revision(self):
        snapshot,pools=fixture()
        bundle=dict(cards=composer.action_cards(compose(snapshot,pools)),publication='p',fingerprint='f',catalog_revision='c')
        before=acceptance.review_rows(bundle)[0]['id']
        bundle['cards'][0]['goals'][0]['target']=120
        with self.assertRaises(ValueError):
            acceptance.metrics(acceptance.review_rows(bundle),{before:'ACCEPT'})
