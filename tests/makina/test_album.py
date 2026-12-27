"""R1.2 time provenance, permanent entries and album-to-QQ presentation."""
import asyncio
from dataclasses import replace
import os
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from nonebot.exception import FinishedException
from PIL import Image

from taiko_bot.makina import achievements, memories
from taiko_bot.makina.collection_catalog import TITLES
from taiko_bot.makina.display_projection import project
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.memory_projection import ENTRIES
from taiko_bot.makina.presentation import render
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.makina.qq import parse
from taiko_bot.runtime.player.center import helpers, messages
from taiko_bot.runtime.player.makina import send_verified
from test_presentation import CHART, catalog, state
import test_collection
from experience import World


class MemoryHistory(unittest.TestCase):
    def setUp(self):
        fixture = test_collection.CollectionLedger()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fx = fixture

    def reconcile(self, c, *, new=False):
        counts = achievements.reconcile(c, 'p', 1, 9900, self.fx.rules, legacy=True)[0]
        return memories.reconcile(c, 'p', counts, self.fx.rules, new_evidence=new)

    def test_thresholds_crown_evidence_legacy_clock_and_permanence(self):
        with self.fx.ledger.transaction() as c:
            for i in range(100):
                self.fx.event(c, str(i), 'discovery', grade='B')
            self.fx.event(c, '0', 'discovery')
            self.fx.event(c, 'a', 'commission', behavior='score_growth')
            self.fx.event(c, 'b', 'specialist')
            mid, eid = self.fx.event(c, 'c', 'crown')
            c.execute("INSERT INTO crown_milestone VALUES('p','c',3,1,?,?)", (mid, eid))
            added = self.reconcile(c)
            self.assertEqual(set(added), {'practice','score','specialist','df','week','achievement',
                                          'explore10','explore30','explore100'})
            self.assertTrue(all(row[1] is None for row in memories.album(c, 'p')))
            self.assertFalse(self.reconcile(c))
            self.assertEqual(len(memories.album(c, 'p')), 9)

    def test_bad_dates_and_multiple_plays_cannot_date_a_breakthrough(self):
        raw = {'week': 1, 'interval_start':None, 'interval_end':None, 'occurred_at':'2026-12-01T02:00:00Z','grade':'A','baseline':'{"record":{"stage_cnt":1}}',
               'observation':'{"record":{"stage_cnt":3}}'}
        self.assertIsNone(memories.play_moment(raw, 'score_growth','x').at)
        self.assertIsNone(memories.play_moment(dict(raw, grade='B'),'discovery','x').at)
        self.assertIsNone(memories.play_moment(dict(raw, occurred_at='2026-12-01'),'discovery','x').at)

    def test_late_earlier_discovery_updates_first_without_second_unlock(self):
        with self.fx.ledger.transaction() as c:
            for day in (3, 2):
                spec = '{"category":"discovery","chart":"day%s"}' % day
                mid = c.execute("INSERT INTO mission(player,week,spec,status) VALUES('p',1,?,'completed')",
                                (spec,)).lastrowid
                c.execute("""INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,
                    achieved,reason,occurred_at,observed_at,rule_version)
                    VALUES('p',1,?,'pub','','A',1,'',?,999,'1')""", (mid, f'2026-12-0{day}T10:15:00+08:00'))
                self.assertEqual('practice' in self.reconcile(c,new=True), day == 3)
                entry = next(r for r in memories.album(c,'p') if r[0]=='practice')
                self.assertEqual(entry[2], f'day{day}')
                self.assertNotIn(entry[1], (999,9900))

    def test_old_equipped_slot_before_unequip_can_only_prove_prior_wear(self):
        with self.fx.ledger.transaction() as c:
            self.fx.event(c, 'x', 'replay')
            self.reconcile(c)
            c.execute("INSERT INTO equipped_title VALUES('p','first_beat')")
            self.assertTrue(memories.remember_equipped(c,'p'))
            c.execute("DELETE FROM equipped_title")
            row = next(r for r in memories.album(c,'p') if r[0]=='equip')
            self.assertEqual(tuple(row), ('equip',None,'',''))

    def test_live_settlement_wear_and_reopen(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = World(root)
            call = lambda cmd: asyncio.run(w.command('makina ' + cmd))
            ids = asyncio.run(w.list_ids())
            for mid in ids:
                call(f'接受 {mid}')
            w.play()
            self.assertIn('回忆解锁',call('结算'))
            self.assertNotIn('回忆解锁',call('结算'))
            self.assertIn('初见鼓点',call('试戴 10'))
            self.assertIn('回忆解锁',call('装备 10'))
            call('卸下称号')
            before = call('回忆详情 12')
            self.assertIn('初见鼓点',before)
            w.engine = GrowthEngine(w.path)
            self.assertEqual(call('回忆详情 12'),before)
            self.assertNotIn('回忆解锁',call('装备 10'))

    def test_purchase_remembers_transaction_clock_and_survives_reopen(self):
        with self.fx.ledger.transaction() as c:
            self.fx.income(c,sand=80)
        self.assertEqual(self.fx.action('quote'),'confirm')
        self.assertEqual(self.fx.action('purchase'),'purchased')
        with self.fx.ledger.transaction() as c:
            self.assertIn('purchase',self.reconcile(c))
        with GrowthEngine(self.fx.path).ledger.transaction() as c:
            self.assertNotIn('purchase',self.reconcile(c))
            record = next(r for r in memories.album(c,'p') if r[0]=='purchase')
            self.assertEqual(tuple(record),('purchase',100,'','first_explorer'))


class AlbumPages(unittest.TestCase):
    def page(self, command, data):
        return render(project(parse('makina ' + command), data, catalog()))

    def test_all_pages_png_and_button_routes(self):
        data = state()
        data.update(inventory={t.id:123456 for t in TITLES}, equipped=TITLES[-1].id,
                    memories=[(key,123456,CHART,'') for key in ENTRIES])
        font = available_font('/home/sigaer/taiko')
        for command in ('', '成就','成就 1','成就 5','成就详情 2','背包 2','称号 999','商店 2','商品 1',
                        '回忆','回忆 3','回忆详情','回忆详情 12'):
            with self.subTest(command=command):
                reply = self.page(command, data)
                self.assertIsNotNone(reply.card)
                image = render_text_image(reply,font)
                with Image.open(image) as png:
                    png.verify()
                    self.assertEqual(png.width,1040)
                self.assertLessEqual(len(reply.controls),10)
                for _, payload in reply.controls:
                    self.assertNotEqual(parse(payload).page_name,'用法')
                self.assertNotIn(CHART,reply.text)
        for command in ('背包','称号','回忆'):
            reply = self.page(command,state())
            self.assertIsNotNone(reply.card)
            self.assertFalse(any('下一页' == label for label,_ in reply.controls))
        self.assertIsNone(self.page('回忆详情 12',state()).card)
        self.assertIn('还差 60 星砂',self.page('商品 1',state()).text)

    def test_card_guard_and_qq_caption_on_one_message(self):
        reply = self.page('商品 1',dict(state(), available_sand=80))
        self.assertIn('兑换后可用 20',reply.text)
        bad_card = replace(reply.card,subtitle='growth_memory')
        with self.assertRaises(UnsafeCopy):
            render_text_image(replace(reply,card=bad_card),available_font('/home/sigaer/taiko'))
        sent = []
        class Transport:
            async def send(self,message):
                sent.append(message)
            async def finish(self):
                raise FinishedException()
        with patch.object(messages,'cache_markdown_image_url',return_value='https://example.invalid/album.png'):
            asyncio.run(send_verified(helpers,Transport(),SimpleNamespace(group_openid='unit',id='1'),
                       reply.text,lambda:None,controls=reply.controls,image=True,reply=reply))
        self.assertEqual(len(sent),1)
        content = sent[0]['markdown'][0].data['markdown'].content
        self.assertIn('![img',content)
        self.assertNotIn('确认请发送',content)
        self.assertIn('请核对后再确认',reply.text)
        self.assertNotIn('makina 兑换 1',''.join(reply.notices))
        self.assertTrue(sent[0]['keyboard'])
