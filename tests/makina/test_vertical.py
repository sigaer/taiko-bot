"""QQ commands through the sole continuous model and native authorization fence."""
import asyncio
import os
import sqlite3
import tempfile
import unittest
from experience import World
from taiko_bot.makina.native import NativeReadError


class Vertical(unittest.TestCase):
    def world(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        return World(temp.name, **options)

    def test_pages_settle_without_accept_and_keep_the_same_assets(self):
        w = self.world()
        call = lambda command: asyncio.run(w.command(command))
        self.assertIn('累计经验 0', call('我的Makina'))
        self.assertIn('持续练习', call('makina 任务'))
        w.play()
        self.assertIn('成长', call('makina 结算'))
        before = w.engine.rebuild(w.fx.player)
        for page in ('成长', '奖励', '历史', '周计划', '成就', '回忆'):
            self.assertTrue(call('makina '+page))
        self.assertEqual(w.engine.rebuild(w.fx.player), before)

    def test_failed_delivery_records_no_exposure(self):
        w = self.world()
        async def fail(text, verify, *, controls=()):
            verify()
            raise ConnectionError('synthetic failed send')
        with self.assertRaises(ConnectionError):
            asyncio.run(w.command('makina 任务', fail))
        self.assertFalse(any(e['eventType']=='RecommendationDelivered' for e in w.fx.store.events()))
        self.assertIn('合成曲', asyncio.run(w.command('makina 任务')))
        self.assertTrue(any(e['eventType']=='RecommendationDelivered' for e in w.fx.store.events()))

    def test_account_switch_during_delivery_and_u0_are_denied(self):
        w = self.world()
        async def switch(text, verify, *, controls=()):
            w.fx.state.virtual = True
            verify()
            self.fail('old account sent')
        with self.assertRaises(NativeReadError):
            asyncio.run(w.command('makina 任务', switch))
        self.assertFalse(any(e['eventType']=='RecommendationDelivered' for e in w.fx.store.events()))
        with self.assertRaises(NativeReadError):
            asyncio.run(w.command('我的Makina'))

    def test_empty_and_veteran_have_an_independent_full_budget(self):
        for options in ({'empty': True}, {'veteran': True}):
            w = self.world(**options)
            self.assertIn('本周奖励机会 0/12', asyncio.run(w.command('makina 周计划')))
            with sqlite3.connect(w.path) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM mission').fetchone()[0], 0)
