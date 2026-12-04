"""QQ command -> native binding + real Publication/BatchStore -> evidence -> SQLite -> QQ."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sqlite3
import tempfile
import unittest

from experience import World
from taiko_bot.makina.engine import GrowthEngine, week_start
from taiko_bot.makina.native import NativeReadError


class Vertical(unittest.TestCase):
    def world(self, **kwargs):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        return World(temp.name, **kwargs)

    def test_six_tracks_accept_after_init_concurrent_settlement_and_rebuild(self):
        w = self.world()
        call = lambda text: asyncio.run(w.command(text))
        self.assertIn('累计经验 0', call('我的真希奈'))
        self.assertIn('羁绊等级 1', call('我的Makina'))
        first = call('真希奈 任务')
        ids = asyncio.run(w.list_ids())
        self.assertGreater(len(ids), 6)
        self.assertEqual(call('真希奈 任务'), first)
        self.assertEqual(first, call('真希奈 任务 2'))
        for mid in ids:
            self.assertIn('约好了', call(f'真希奈 接受 {mid}'))
        self.assertIn('还没有确认新的完成记录', call('真希奈 结算'))
        self.assertIn('累计经验 0', call('真希奈 主页'))
        w.play()
        with ThreadPoolExecutor(4) as workers:
            completed = list(workers.map(lambda _: call('真希奈 结算'), range(4)))
        self.assertEqual(sum(f'完成 {len(ids)} 项' in msg for msg in completed), 1)
        w.engine = GrowthEngine(w.path)
        self.assertIn('已到达「闪耀一周」', call('真希奈 主页'))
        self.assertIn('还没有确认新的完成记录', call('真希奈 结算'))
        with sqlite3.connect(w.path) as db:
            specs = [json.loads(row[0]) for row in db.execute("SELECT spec FROM mission WHERE status='completed'")]
            self.assertEqual({s['category'] for s in specs},
                             {'replay','discovery','score_growth','specialist','crown','commission'})
            self.assertEqual(db.execute('SELECT DISTINCT grade FROM evidence_event WHERE achieved').fetchall(), [('A',)])
            self.assertEqual(db.execute('SELECT COUNT(tier) FROM reward').fetchone()[0], 5)
        w.now += 7 * 86400
        call('真希奈 结算')
        self.assertIn('累计羁绊 4', call('真希奈 羁绊'))
        self.assertEqual(w.engine.rebuild(w.fx.player), dict(exp=100, sand=80, bond=4))

    def test_only_confirmed_visible_actions_count_once(self):
        w = self.world()
        async def fail(text, verify, *, controls=()):
            verify()
            raise ConnectionError('synthetic QQ refused message')
        with self.assertRaises(ConnectionError):
            asyncio.run(w.command('真希奈 委托', fail))
        deliveries = lambda: [e['actionId'] for e in w.fx.store.events() if e['eventType'] == 'RecommendationDelivered']
        self.assertEqual(deliveries(), [])
        listed = asyncio.run(w.command('真希奈 委托'))
        self.assertIn('合成曲', listed)
        self.assertEqual(asyncio.run(w.command('真希奈 委托')), listed)
        with sqlite3.connect(w.path) as db:
            expected = {s['action']['actionId'] for (raw,) in db.execute('SELECT spec FROM mission')
                        if (s := json.loads(raw))['category'] == 'commission'}
        self.assertEqual(sorted(deliveries()), sorted(expected))

    def test_account_switch_during_delivery_and_u0_denied(self):
        w = self.world()
        async def switch(text, verify, *, controls=()):
            w.fx.state.virtual = True
            verify()
            self.fail('previous account message was sent')
        with self.assertRaises(NativeReadError):
            asyncio.run(w.command('真希奈 委托', switch))
        self.assertFalse(any(e['eventType'] == 'RecommendationDelivered' for e in w.fx.store.events()))
        with self.assertRaisesRegex(NativeReadError, 'merged'):
            asyncio.run(w.command('我的Makina'))
        w.fx.state.virtual = False
        mid = asyncio.run(w.list_ids())[0]
        asyncio.run(w.command(f'真希奈 接受 {mid}'))
        w.fx.player = '10002'
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        w.rows = []
        w.publish(w.now)
        self.assertIn('没找到这项本周练习', asyncio.run(w.command(f'真希奈 详情 {mid}')))
        self.assertIn('累计经验 0', asyncio.run(w.command('我的Makina')))

    def test_empty_and_veteran_availability(self):
        empty = self.world(empty=True)
        self.assertEqual(asyncio.run(empty.list_ids()), [])
        plan = asyncio.run(empty.command('真希奈 周计划'))
        for name in ('日常陪伴', '成长训练', '特别挑战'):
            self.assertIn(name + ' · 暂无适合的练习', plan)
        # Every crown is taken and every chart has been played: the week has
        # neither of those practices, and cannot reach its last stage.
        veteran = self.world(veteran=True)
        listed = asyncio.run(veteran.command('真希奈 任务'))
        for name in ('皇冠挑战', '新谱探索'):
            self.assertNotIn(name, listed)
        self.assertIn('专项练习', listed)
        plan = asyncio.run(veteran.command('真希奈 周计划'))
        self.assertNotIn('暂无适合的练习', plan)
        self.assertNotIn('闪耀一周', plan)
        for mid in asyncio.run(veteran.list_ids()):
            asyncio.run(veteran.command(f'真希奈 接受 {mid}'))
        veteran.play()
        self.assertIn('已到达「默契相伴」', asyncio.run(veteran.command('真希奈 结算')))
        self.assertEqual(veteran.engine.rebuild(veteran.fx.player)['sand'], 55)

    def test_delayed_wahlap_credits_old_week_after_close(self):
        w = self.world()
        old_week = week_start(w.now)
        for mid in asyncio.run(w.list_ids()):
            asyncio.run(w.command(f'真希奈 接受 {mid}'))
        w.now = old_week + 8 * 86400 + 1
        asyncio.run(w.command('真希奈 结算'))
        w.play(play_at=old_week + 7 * 86400 - 10)
        asyncio.run(w.command('真希奈 结算'))
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute("SELECT week,SUM(sand) FROM reward WHERE kind='CompensationTier' GROUP BY week").fetchall(),
                             [(old_week,80)])
        self.assertIn('累计羁绊 4', asyncio.run(w.command('我的Makina')))

    def test_started_at_issue_settles_on_the_next_request_after_a_batch_change(self):
        w = self.world()
        call = lambda text: asyncio.run(w.command(text))
        call('我的Makina')
        with sqlite3.connect(w.path) as db:
            offers = [(mid, json.loads(raw)) for mid, raw in db.execute('SELECT id,spec FROM mission')]
            self.assertEqual(db.execute('SELECT COUNT(*) FROM mission WHERE baseline IS NULL').fetchone()[0], 0)
        mid, pb = next((i,s) for i,s in offers if s['category'] == 'score_growth' and s['action']['module'] == 'pb')
        other_id, other = next((i,s) for i,s in offers if s['category'] == 'commission')
        self.assertIn('约好了', call(f'真希奈 接受 {other_id}'))
        # The owner publishes an unrelated new display batch. Old goals retain
        # their original IDs, and each was started when issued, before this play.
        w.play()
        w.fx.offer([])
        self.assertIn('已完成', call(f'真希奈 详情 {mid}'))
        self.assertIn('已完成', call(f'真希奈 详情 {other_id}'))
        self.assertIn('还没有确认新的完成记录', call('真希奈 结算'))
        with sqlite3.connect(w.path) as db:
            for practice in (mid, other_id):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM reward WHERE mission_id=?', (practice,)).fetchone()[0], 1)
            spec = json.loads(db.execute('SELECT spec FROM mission WHERE id=?', (other_id,)).fetchone()[0])
            self.assertEqual(spec['action'], other['action'])

    def test_shelf_replacement_then_budget_adjustment_and_abandon(self):
        # A practice can only be replaced from a chart the sheet shows and the
        # plan has not used, so this sheet shows more charts than the week takes.
        w = self.world(spare=True)
        call = lambda text: asyncio.run(w.command(text))
        call('我的真希奈')
        with sqlite3.connect(w.path) as db:
            replays = [(mid, json.loads(raw)) for mid,raw in db.execute('SELECT id,spec FROM mission')
                       if json.loads(raw)['category'] == 'replay']
            keep, _ = replays[-1]
            mid, original = replays[0]
            cap = db.execute('SELECT original_cap FROM cycle').fetchone()[0]
        call(f'真希奈 放弃 {keep}')
        w.fx.set_offered(int(original['chart'].split(':')[1]), False)
        call('真希奈 结算')
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute('SELECT status FROM mission WHERE id=?', (mid,)).fetchone()[0], 'replaced')
            substitute = json.loads(db.execute('SELECT spec FROM mission WHERE replaces=?', (mid,)).fetchone()[0])
            self.assertEqual(substitute['kind'], original['kind'])
            self.assertNotEqual(substitute['chart'], original['chart'])
        for song in range(1,31):
            w.fx.set_offered(song, False)
        call('真希奈 结算')
        plan = call('真希奈 周计划')
        self.assertIn('本周成长 0/100', plan)
        self.assertNotIn('初始上限', plan)
        with sqlite3.connect(w.path) as db:
            self.assertGreater(db.execute("SELECT COUNT(*) FROM activity WHERE kind='CycleBudgetAdjusted'").fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT status FROM mission WHERE id=?', (keep,)).fetchone()[0], 'abandoned')
        self.assertEqual(w.engine.rebuild(w.fx.player)['sand'], 0)

    def test_hiroba_two_post_acceptance_publications_one_command(self):
        for crossing in (False, True):
            with self.subTest(crossing=crossing):
                w = self.world(source='hiroba')
                call = lambda text: asyncio.run(w.command(text))
                call('我的Makina')
                with sqlite3.connect(w.path) as db:
                    mid, = db.execute("SELECT id FROM mission WHERE json_extract(spec,'$.category')='replay' LIMIT 1").fetchone()
                self.assertIn('约好了', call(f'真希奈 接受 {mid}'))
                w.now += 60
                w.publish(w.now - 5)
                if crossing:
                    w.now = week_start(w.now) + 7 * 86400
                w.play()
                # No intervening QQ request. Reopen the engine to exercise the
                # stored acceptance baseline and the owner's immutable receipts.
                w.engine = GrowthEngine(w.path)
                # Every issued practice was started with it, so each one played counts.
                # Two snapshots on either side of a Monday count as well: the practice
                # continues into the new week, still kept, and is paid there.
                self.assertRegex(call('真希奈 结算'), r'完成 [1-9]\d* 项')
                with sqlite3.connect(w.path) as db:
                    chart, = db.execute("SELECT json_extract(spec,'$.chart') FROM mission WHERE id=?", (mid,)).fetchone()
                    proof = db.execute(
                        'SELECT e.grade,e.occurred_at,e.interval_start,e.interval_end,m.week,m.id FROM evidence_event e '
                        "JOIN mission m ON m.id=e.mission_id WHERE json_extract(m.spec,'$.chart')=? "
                        "AND json_extract(m.spec,'$.category')='replay' AND e.achieved=1", (chart,)).fetchall()
                self.assertEqual([entry[:2] for entry in proof], [('B',None)])
                self.assertLess(proof[0][2], proof[0][3])
                self.assertEqual(proof[0][4], week_start(w.now))
                self.assertEqual(proof[0][5] == mid, not crossing)
