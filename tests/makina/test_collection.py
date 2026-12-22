"""Targeted ledger, catalog and player display contracts. No QQ actor or transport."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.makina import achievements, collection
from taiko_bot.makina.collection_catalog import ACHIEVEMENTS, TITLES, BY_ID, BY_NUMBER
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.ledger import Ledger
from taiko_bot.makina.display_projection import project
from taiko_bot.makina.presentation import render
from taiko_bot.makina.qq import parse
from test_presentation import state, catalog


class CollectionLedger(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name, 'collection.sqlite')
        self.ledger = Ledger(self.path)
        self.rules = load_rules()
        with self.ledger.transaction() as c:
            c.execute("INSERT INTO player VALUES('p',1,'{}','{}')")
            c.execute("INSERT INTO profile(player) VALUES('p')")
            c.execute("INSERT INTO cycle VALUES('p',1,2,3,'{}','{}','{}',0,NULL)")

    @staticmethod
    def income(c, exp=0, sand=0, bond=0, tier=4):
        c.execute("""INSERT INTO reward(player,week,kind,entitlement,tier,exp,sand,bond,at,reason,reference,
                     rule_version,normalization_version) VALUES('p',1,'WeeklyTier',?,?,?,?,?,1,'','','','')""",
                  (str(tier), tier, exp, sand, bond))

    @staticmethod
    def event(c, chart, category, grade='A', behavior=None, proof=None):
        spec = dict(chart=chart, category=category)
        if behavior:
            spec['behavior_category'] = behavior
        mid = c.execute("INSERT INTO mission(player,week,spec,status) VALUES('p',1,?,'completed')",
                        (json.dumps(spec),)).lastrowid
        eid = c.execute("""INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,achieved,
                    reason,observed_at,rule_version) VALUES('p',1,?,'pub',?,?,?,'',1,'1')""",
                        (mid, proof or str(mid), grade, grade in ('A', 'B'))).lastrowid
        return mid, eid

    def reconcile(self, c, legacy=True):
        return achievements.reconcile(c, 'p', 1, 100, self.rules, legacy=legacy)

    def action(self, verb, number=1):
        with self.ledger.transaction() as c:
            return collection.act(c, 'p', verb, number, 100)

    def test_verified_history_and_all_crossed_stages(self):
        with self.ledger.transaction() as c:
            for chart in range(30):
                self.event(c, str(chart), 'discovery', grade='B')
            for grade in ('Unknown', 'C'):
                self.event(c, grade, 'discovery', grade=grade)
            for _ in range(2):
                self.event(c, 'same', 'score_growth')
                self.event(c, 'same', 'commission', behavior='specialist', proof='same-proof')
            self.event(c, 'next', 'specialist')
            mid, eid = self.event(c, 'df', 'crown')
            c.execute("INSERT INTO crown_milestone VALUES('p','df',3,1,?,?)", (mid, eid))
            self.income(c, exp=100000, bond=10000)
            self.income(c, tier=5)
            counts, unlocked, added = self.reconcile(c)
            self.assertEqual((counts['exploration'], counts['score'], counts['specialist'], counts['commission']),
                             (30, 1, 2, 2))
            self.assertEqual((counts['df'], counts['fc'], counts['clear']), (1, 0, 0))
            self.assertEqual((counts['variety_week'], counts['high_growth_week']), (1, 1))
            self.assertTrue(all(unlocked[k] for k in ('practice_1', 'exploration_1', 'exploration_10',
                                                      'exploration_30', 'companion_2', 'makina_level_30')))
            self.assertEqual(len(added), len(unlocked))
            self.assertEqual(self.reconcile(c, False)[2], [])
            self.assertEqual(set(collection.holdings(c, 'p')[0]), {'first_beat','library_explorer','lasting_partner'})
            self.assertEqual(c.execute('SELECT SUM(sand) FROM reward').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT count(*) FROM activity').fetchone()[0], len(unlocked))

    def test_unknown_c_abandoned_and_commission_without_behavior(self):
        with self.ledger.transaction() as c:
            self.event(c, 'a', 'discovery', 'Unknown')
            self.event(c, 'b', 'score_growth', 'C')
            self.event(c, 'c', 'commission')
            c.execute("INSERT INTO mission(player,week,spec,status) VALUES('p',1,'{}','abandoned')")
            self.assertFalse(self.reconcile(c)[1])
            for behavior in ('discovery', 'replay', 'specialist'):
                self.event(c, behavior, 'commission', behavior=behavior)
            self.assertEqual(self.reconcile(c, False)[0]['variety_week'], 0)

    def test_dual_unlock_only_grants_one_entitlement(self):
        from dataclasses import replace
        with self.ledger.transaction() as c, patch.object(achievements, 'ACHIEVEMENTS', (
                ACHIEVEMENTS[0], replace(ACHIEVEMENTS[0], id='another_first'))):
            self.event(c, 'a', 'replay')
            self.assertEqual(len(self.reconcile(c)[1]), 2)
            self.assertEqual(len(collection.holdings(c, 'p')[0]), 1)

    def test_concurrent_confirm_and_cache_repair(self):
        self.assertEqual(self.action('purchase'), 'insufficient')
        self.assertEqual(self.action('equip'), 'unowned')
        with self.ledger.transaction() as c:
            self.income(c, sand=80)
        self.assertEqual(self.action('purchase'), 'review')
        self.assertEqual(self.action('purchase'), 'review')
        self.assertEqual(self.action('quote'), 'confirm')
        with ThreadPoolExecutor(4) as pool:
            statuses = list(pool.map(lambda _: self.action('purchase'), range(8)))
        self.assertEqual(statuses.count('purchased'), 1)
        self.assertEqual(statuses.count('owned'), 7)
        from types import SimpleNamespace
        rebuilt = GrowthEngine(self.path).repair_profile(SimpleNamespace(player_id='p'), validate=lambda: None)
        self.assertEqual(rebuilt['sand'], 80)
        with self.ledger.transaction() as c:
            self.assertEqual(collection.available_sand(c, 'p'), 20)
            self.assertEqual(tuple(c.execute('SELECT price,catalog_version FROM purchase').fetchone()), (60,'1.0'))
            self.assertEqual(c.execute('SELECT sand FROM profile').fetchone()[0], 80)
            self.assertEqual(c.execute('SELECT source_reference FROM inventory_entitlement').fetchone()[0], 'purchase/1')
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], 1)

    def test_inventory_failure_aborts_charge_and_keeps_quote(self):
        with self.ledger.transaction() as c:
            self.income(c, sand=80)
            c.execute("""CREATE TRIGGER fault BEFORE INSERT ON inventory_entitlement
                         BEGIN SELECT RAISE(ABORT,'inventory failed'); END""")
        self.action('quote')
        with self.assertRaises(sqlite3.IntegrityError):
            self.action('purchase')
        with self.ledger.transaction() as c:
            self.assertEqual(collection.available_sand(c,'p'), 80)
            self.assertEqual(collection.holdings(c,'p'), ({}, None))
            c.execute('DROP TRIGGER fault')
        self.assertEqual(self.action('purchase'), 'purchased')

    def test_all_products_permanent_and_equippable(self):
        products = [t for t in TITLES if t.price]
        self.assertEqual((len(products),sum(t.price for t in products)), (11,3010))
        self.assertEqual(len(BY_NUMBER), len(BY_ID))
        from taiko_bot.makina.legacy_catalog import MILESTONES
        self.assertEqual({s.item_id for s in (*ACHIEVEMENTS, *MILESTONES) if s.item_id},
                         {t.id for t in TITLES if not t.price})
        with self.ledger.transaction() as c:
            self.income(c, sand=3010)
        for title in products:
            self.action('quote', title.number)
            self.assertEqual(self.action('purchase', title.number), 'purchased')
            self.assertEqual(self.action('equip', title.number), 'equipped')
            self.assertEqual(self.action('equip', title.number), 'equipped')
            with self.ledger.transaction() as c:
                self.assertEqual(collection.holdings(c, 'p')[1], title.id)
        self.action('unequip')
        self.action('unequip')
        with self.ledger.transaction() as c:
            self.assertEqual(len(collection.holdings(c, 'p')[0]), 11)
            self.assertEqual(collection.available_sand(c, 'p'), 0)
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            for table in ('purchase','inventory_entitlement'):
                for sql in (f'DELETE FROM {table}', f'UPDATE {table} SET player=player'):
                    with self.assertRaises(sqlite3.IntegrityError):
                        c.execute(sql)


class CollectionCopy(unittest.TestCase):
    def test_complete_pages_and_button_budget(self):
        data = state()
        data.update(available_sand=0, inventory={t.id: 123456789 for t in TITLES}, equipped=TITLES[-1].id)
        for command in ('成就', '背包', '称号', '商店'):
            for page in range(1,7):
                parsed = parse(f'makina {command} {page}')
                reply = render(project(parsed, data, catalog()))
                self.assertLessEqual(len(reply.controls),10)
                for _, payload in reply.controls:
                    self.assertNotEqual(parse(payload).page_name,'用法')
        for number in range(1,15):
            reply = render(project(parse(f'makina 成就详情 {number}'), data, catalog()))
            self.assertIn('当前进度', reply.text)
        for sand, buy in ((0,False),(60,True)):
            data.update(available_sand=sand, inventory={})
            reply = render(project(parse('makina 商品 1'),data,catalog()))
            self.assertEqual(('确认兑换','makina 兑换 1') in reply.controls,buy)
        data.update(available_sand=20, inventory={TITLES[0].id:1}, equipped=TITLES[0].id)
        for page in ('主页','成长'):
            reply = render(project(parse('makina '+page), data, catalog()))
            self.assertIn('星砂 20', reply.text)
            self.assertIn('当前称号 · 初次探索者', reply.text)
