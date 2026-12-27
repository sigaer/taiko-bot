"""Real batch persistence and authorized two-image rotation with synthetic transport."""
import asyncio
from contextlib import ExitStack
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nonebot.exception import FinishedException
from taiko_bot.runtime.player.authority import AuthorizedDelivery
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore


class RotationRoute(unittest.TestCase):
    def setUp(self):
        from taiko_bot.runtime import player
        from test_native import action
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])))
        self.root, self.trace, self.sent, self.rendered = root, [], [], []
        self.allowed, self.fail_at, self.revoke_after, self.official = True, None, None, False
        self.player = '7'
        self.current = dict(_meta=dict(source='wahlap', source_account='7'), songs=[])
        self.publication = dict(commitId='pub1', sequence=1)
        self.pool = [dict(action(i), currentScore=820000, status='当前分数') for i in range(1, 13)]
        self.material = lambda: dict(catalogRevision='c', cohortRevision='c', coreVersion='qa', modelVersions={},
                                     scoringAssumption='', candidatePool=self.pool)
        self.store = BatchStore(root/'batches', self.player, makina_root=None)
        self.eligible = {a['chart_id'] for a in self.pool}
        self.provider = SimpleNamespace(verify=lambda _: self.verify())
        async def finish_image(transport, event, image, **options):
            if self.official:
                await transport.send(image)
                return await transport.finish()
            return await transport.finish(image)
        async def finish_text(transport, event, text, **options):
            return await transport.finish(text.encode())
        self.fake_entry = SimpleNamespace(AuthorizedDelivery=AuthorizedDelivery, TinfoUnavailable=ValueError,
            create_provider=lambda: self.provider, helpers=SimpleNamespace(
                _finish_image_reply=finish_image, _finish_text_reply=finish_text, get_identity_key=lambda **kw: 'onebot_v11:owner',
                _normalize_identity_key=lambda key:key))
        name = 'taiko_bot.runtime.player._rotation_route_test'
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[2]/'taiko_bot/runtime/player/unified_recommendation.py')
        route = importlib.util.module_from_spec(spec)
        with patch.object(player, 'entry', self.fake_entry, create=True), patch.dict(sys.modules, {'taiko_bot.runtime.player.entry':self.fake_entry}):
            spec.loader.exec_module(route)
        self.route = route
        self.stack.enter_context(patch.object(route, 'locations', lambda:(self.store.path.parent,root/'userdata',root/'songs')))
        self.stack.enter_context(patch.object(route, '_verify_publication', lambda *args:self.verify()))
        self.stack.enter_context(patch.object(route, 'catch_up', lambda *args, **kw:None))
        self.stack.enter_context(patch.object(route, 'query', self.query))
        self.stack.enter_context(patch.object(route, 'render_image', self.render))
        self.settle_patch = patch.object(route, '_settle_makina', self.settle)
        self.settle_patch.start()
        self.addCleanup(self.settle_patch.stop)
        self.prepare_patch = patch.object(route, '_prepare_makina', lambda *args:None)
        self.prepare_patch.start()
        self.addCleanup(self.prepare_patch.stop)
        outer = self
        class Matcher:
            async def send(self, image, **options):
                outer.verify()
                index = len(outer.sent)+1
                outer.trace.append('send/'+image.decode())
                if outer.fail_at == index:
                    raise TimeoutError('no adapter acknowledgement')
                outer.sent.append(image)
                if outer.revoke_after == index:
                    outer.allowed = False
            async def finish(self, *args, **options):
                if args:
                    await self.send(*args, **options)
                raise FinishedException()
        self.matcher = Matcher()
        self.monitor = SimpleNamespace(enroll=lambda _:None)

    def verify(self):
        if not self.allowed:
            raise PermissionError('binding changed')

    def query(self, root, player, publication, current, songs, observed, *, operation, verify, previous_families):
        self.trace.append('query/'+operation)
        return self.store.query(publication['commitId'], digest(current), current, self.material,
                                operation=operation, verify=verify, sequence=publication['sequence'], previous_families=previous_families)

    def render(self, sheet):
        self.rendered.append(sheet)
        self.assertTrue(all(len(s.cards)<=4 for s in sheet.sections))
        return b'settlement' if sheet.settlement else b'new'

    def settle(self, *args):
        self.trace.append('makina')
        return ()

    def call(self, operation='rotate', *, owner=True):
        actor = self.fake_entry.helpers.get_identity_key()
        private = SimpleNamespace(authorized_target=SimpleNamespace(actor=actor, principal=actor if owner else 'other',
                                  user_id=self.player, members=(self.player,)), current_failure=None, current=self.current)
        self.provider.recommendation_publication = self.publication
        self.provider.recommendation_observed_at = 1
        try:
            asyncio.run(self.route.handle(operation, private, self.provider, self.matcher, SimpleNamespace(), self.monitor))
        except FinishedException:
            pass

    def seed(self):
        batch = self.store.query(self.publication['commitId'], digest(self.current), self.current, self.material,
                                 sequence=self.publication['sequence'])
        ids = [a['actionId'] for a in batch['displayActions']]
        self.store.deliver(batch['batchId'], ids, record_sheet=True)
        return batch, ids

    def test_rotate_excludes_the_held_families_across_publications(self):
        self.seed()
        self.call('rotate')
        previous = {a['family'] for a in self.store.held_sheet()['displayActions']}
        self.publication = dict(commitId='pub2', sequence=2)
        self.store.query('pub2', digest(self.current), self.current, self.material, sequence=2)
        self.call('rotate')
        new = {a['family'] for a in self.store.held_sheet()['displayActions']}
        self.assertEqual(len(new), len(previous))
        self.assertTrue(new.isdisjoint(previous))

    def test_saved_preferences_reach_the_acknowledged_sheet_only_on_rotation(self):
        from test_recommendation_preferences import pool
        self.pool = pool()
        self.store.makina_root = self.root / 'makina'
        self.store.makina_root.mkdir()
        self.call('query')
        held = self.store.held_sheet()
        with sqlite3.connect(self.store.makina_root / 'growth.sqlite3') as db:
            db.execute('CREATE TABLE practice_preferences(player TEXT PRIMARY KEY, practice_focus TEXT, '
                       'challenge_intensity TEXT, preference_updated_at INTEGER)')
            db.execute("INSERT INTO practice_preferences VALUES('7','皇冠','挑战',1)")
        self.call('query')
        self.assertEqual(self.store.held_sheet(), held)
        def render(sheet):
            self.rendered.append(sheet)
            return b'settlement' if sheet.settlement else b'new'
        # This route uses the real projection and receipt, allowing six crown
        # cards instead of the unchanged default four-card assertion above.
        with patch.object(self.route, 'render_image', render):
            self.call('rotate')
        new = self.store.held_sheet()
        self.assertEqual(len(new['displayActions']), 16)
        self.assertEqual(sum(a['module'] == 'crown' for a in new['displayActions']), 6)
        self.assertEqual(len(self.rendered[-1].action_ids), 16)
        self.assertNotEqual(new, held)

    def test_both_transports_send_settlement_then_rotate_then_new(self):
        for official in (False, True):
            self.official = official
            self.sent.clear(); self.trace.clear()
            self.seed()
            self.call()
            self.assertEqual(self.sent, [b'settlement', b'new'])
            self.assertLess(self.trace.index('makina'), self.trace.index('send/settlement'))
            self.assertLess(self.trace.index('send/settlement'), self.trace.index('query/rotate'))
            self.assertLess(self.trace.index('query/rotate'), self.trace.index('send/new'))
            self.assertEqual(self.rendered[-2].action_ids, ())
            self.assertFalse(any(c.done or c.progress for s in self.rendered[-1].sections for c in s.cards))

    def test_every_rotation_sends_even_an_empty_settlement_picture(self):
        self.call()
        self.assertEqual(self.sent, [b'settlement', b'new'])
        self.assertFalse(any(s.cards for s in self.rendered[0].sections))

    def test_failed_first_image_never_rotates_or_records_new_delivery(self):
        self.seed()
        before = self.store.events()
        self.fail_at = 1
        with self.assertRaises(TimeoutError):
            self.call()
        self.assertNotIn('query/rotate', self.trace)
        self.assertEqual(self.store.events(), before)

    def test_failed_second_image_does_not_replace_last_acknowledged_sheet(self):
        from taiko_bot.portfolio.sheet_history import last
        _, ids = self.seed()
        self.fail_at = 2
        with self.assertRaises(TimeoutError):
            self.call()
        with self.store._transaction(read=True) as conn:
            self.assertEqual(last(conn)[1], ids)
        self.assertEqual(self.sent, [b'settlement'])

    def test_authorization_changed_after_first_send_blocks_new_sheet(self):
        self.seed()
        self.revoke_after = 1
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.sent, [b'settlement'])

    def test_query_only_sends_one_new_sheet(self):
        self.seed()
        self.call('query')
        self.assertEqual(self.sent, [b'new'])
        self.assertFalse(any(e.startswith('query/') or e == 'makina' for e in self.trace))

    def test_held_view_defers_score_read_to_a_verified_native_lease(self):
        from test_native import _Connection
        from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
        from taiko_store.reader import ScoreReadView

        world = self.native_world()
        self.call('query')
        fx = world.fx
        provider = TinfoHostProvider(connection_factory=lambda: _Connection(fx.state), userdata_root=fx.userdata)
        with patch.object(ScoreReadView, 'current_raw', side_effect=AssertionError('duplicate raw read')), \
                patch.object(ScoreReadView, 'decoded', side_effect=AssertionError('duplicate decode')):
            scope = provider.prepare(fx.actor, fx.actor, recommendation_command=True,
                                     held_recommendation=self.route.has_held_sheet)
        self.assertIsNone(scope.current)
        self.assertIsNone(scope.current_failure)
        self.assertEqual(provider.recommendation_publication, {k: fx.publication[k] for k in ('sequence', 'commitId')})
        provider.verify(scope)

    def test_query_after_publication_reads_held_goals_without_settling(self):
        world = self.native_world()
        self.call('query')
        original = [(c.action_id, c.chart_id) for s in self.rendered[-1].sections for c in s.cards]
        receipt = self.store.held_receipt()
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        # Background material may move to a new Publication before the player returns.
        self.store.query(self.publication['commitId'], digest(self.current), self.current, self.material,
                         sequence=self.publication['sequence'])
        events = self.store.events()
        self.trace.clear()
        self.call('query')
        cards = [c for s in self.rendered[-1].sections for c in s.cards]
        self.assertEqual([(c.action_id, c.chart_id) for c in cards], original)
        self.assertTrue(any(c.done and '970,000 → 900,000' in c.lines for c in cards))
        self.assertTrue(all(not hasattr(c, 'reward_status') for c in cards))
        self.assertEqual(self.store.held_receipt(), receipt)
        self.assertEqual(self.store.events(), events)
        self.assertFalse(any(e.startswith('query/') or e == 'makina' for e in self.trace))
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM weekly_reward_opportunity').fetchone()[0], 0)

    def test_rebound_owner_gets_reference_only_but_a_score_visitor_keeps_ordinary_standing(self):
        from test_native import action
        world = self.native_world(pool=[action(1)])

        def card(*, owner=True):
            self.call('query', owner=owner)
            result, = (c for s in self.rendered[-1].sections for c in s.cards)
            return result

        original = card()
        before = self.store.held_receipt()
        self.assertIsNone(original.progress)
        self.assertEqual(card().progress, '待游玩')
        world.fx.state.records = [(2, world.fx.actor, self.player, 1, 1, world.fx.source, 0)]
        self.assertIsNone(card().progress)
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        owner_card = card()
        self.assertEqual(owner_card.progress, '当前达标')
        self.assertTrue(owner_card.reference)
        self.assertFalse(owner_card.done or owner_card.golden)
        self.assertEqual(owner_card.lines, ('970,000 → 900,000',))
        with patch.object(self.route, '_held_progress', side_effect=AssertionError('visitor read the owner ledger')):
            visitor = card(owner=False)
        self.assertTrue(visitor.done and visitor.golden)
        self.assertEqual(visitor.progress, '已达成 · 金合格')
        self.assertEqual(self.store.held_receipt(), before)
        with sqlite3.connect(world.path) as conn:
            for table in ('practice_event', 'reward'):
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)

    def test_every_sheet_names_its_player(self):
        self.current = dict(self.current, profile=dict(gameCostume=dict(mydon_name='鼓手 A')))
        self.seed()
        self.call('query')
        self.call('rotate')
        self.call('query', owner=False)
        self.assertEqual([(s.settlement, s.player) for s in self.rendered],
                         [(False, '鼓手 A'), (True, '鼓手 A'), (False, '鼓手 A'), (False, '鼓手 A')])

    def test_native_held_sheet_names_its_player_from_the_lease(self):
        world = self.native_world()
        publish = world.fx.publish
        world.fx.publish = lambda payload, *args, **kw: publish(
            dict(payload, profile=dict(gameCostume=dict(mydon_name='鼓手 B'))), *args, **kw)
        world.publish(world.now - 20)
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call('query')
        self.call('query')  # held: the provider skipped decoding, the native lease has the name
        self.assertEqual([s.player for s in self.rendered], ['鼓手 B', '鼓手 B'])

    def test_generated_but_unsent_rotation_and_makina_page_do_not_become_last_sheet(self):
        from taiko_bot.portfolio.sheet_history import last
        batch, ids = self.seed()
        next_batch = self.store.query(self.publication['commitId'], digest(self.current), self.current,
                                      self.material, operation='rotate', sequence=1)
        other = [a['actionId'] for a in next_batch['displayActions']]
        self.assertNotEqual(ids, other)
        self.store.deliver(batch['batchId'], other[:1])  # a Makina detail, not a Bot sheet
        with self.store._transaction(read=True) as conn:
            self.assertEqual(last(conn)[1], ids)
        rows = self.store.settlement(self.current, 'pub1', self.eligible, verify=self.verify)
        self.assertEqual([r['action']['actionId'] for r in rows], ids)

    def test_visitor_cannot_rotate_and_query_does_not_record_a_delivery(self):
        self.seed()
        before = self.store.events()
        self.call(owner=False)
        self.assertNotIn('query/rotate', self.trace)
        self.assertNotIn('makina', self.trace)
        self.assertFalse(self.rendered)
        self.sent.clear()
        self.call('query', owner=False)
        self.assertEqual(self.sent, [b'new'])
        self.assertEqual(self.store.events(), before)

    def native_world(self, *, pool=None):
        from experience import World
        (self.root/'world').mkdir()
        world = World(self.root/'world', delivered=False)
        world.publish(world.now-30)  # fresh immutable batch with presentation fields
        self.player = world.fx.player
        self.store = world.fx.store
        self.current, self.publication = world.fx.current, world.fx.publication
        self.pool = [dict(a, currentScore=820000, status='当前分数') for a in (pool or world.pool())]
        self.eligible = {a['chart_id'] for a in self.pool}
        self.fake_entry.create_provider = lambda:world.fx.provider
        world.fx.provider.verify = lambda _:self.verify()
        self.fake_entry.helpers.get_identity_key = lambda **kw:world.fx.actor
        self.stack.enter_context(patch.object(self.route, 'locations', lambda:(world.fx.batches, world.fx.userdata, world.fx.songs)))
        self.stack.enter_context(patch.object(self.route, 'time', lambda:world.now))
        self.stack.enter_context(patch.dict(os.environ, {'TAIKO_MAKINA_STATE':str(world.path.parent)}))
        self.settle_patch.stop()
        self.prepare_patch.stop()
        return world

    def test_real_makina_settles_once_across_repeated_rotations(self):
        world = self.native_world()
        self.call('query')
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call()
        first = world.engine.rebuild(world.fx.player)
        self.assertGreater(first['exp'], 0)
        self.assertFalse(hasattr(self.rendered[-2], 'rewards'))
        self.call()
        self.assertEqual(world.engine.rebuild(world.fx.player), first)
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM mission').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 9)

    def test_repeated_training_goal_needs_a_new_play_after_each_delivered_sheet(self):
        from experience import World
        world = self.native_world(pool=[World.pool()[4]])
        self.call('query')
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call('rotate')
        self.assertTrue(any(c.done for s in self.rendered[-2].sections for c in s.cards))
        previous = world.engine.rebuild(world.fx.player)
        for _ in range(3):
            world.now += 60
            self.call('rotate')
            self.assertFalse(any(s.cards for s in self.rendered[-2].sections))
            self.assertEqual(world.engine.rebuild(world.fx.player), previous)
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call('rotate')
        self.assertTrue(any(c.done for s in self.rendered[-2].sections for c in s.cards))

    def test_failed_new_sheet_creates_no_targets_baselines_or_fake_receipt(self):
        world = self.native_world()
        asyncio.run(world.command('我的Makina'))
        self.fail_at = 1
        with self.assertRaises(TimeoutError):
            self.call('query')
        self.assertEqual(world.fx.store.growth_deliveries(), [])
        with sqlite3.connect(world.path) as conn:
            for table in ('practice_target', 'practice_observation', 'weekly_reward_opportunity'):
                self.assertEqual(conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)

    def test_acknowledged_sheet_recovers_after_domain_sync_failure(self):
        world = self.native_world()
        asyncio.run(world.command('我的Makina'))
        with patch.object(self.route, '_sync_makina', side_effect=RuntimeError('interrupted after receipt')):
            self.call('query')
        self.assertEqual(self.sent, [b'new'])
        self.assertEqual(len(world.fx.store.growth_deliveries()), 1)
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM practice_target').fetchone()[0], 0)
        asyncio.run(world.command('我的Makina'))
        with sqlite3.connect(world.path) as conn:
            before = conn.execute('SELECT id,spec,started_at,baseline FROM practice_target').fetchall()
            self.assertTrue(before)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM reward').fetchone()[0], 0)
        asyncio.run(world.command('我的Makina'))
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT id,spec,started_at,baseline FROM practice_target').fetchall(), before)

    def test_second_image_failure_preserves_settlement_and_creates_no_new_targets(self):
        world = self.native_world()
        self.call('query')
        with sqlite3.connect(world.path) as conn:
            before = conn.execute('SELECT id,spec,started_at,baseline FROM practice_target').fetchall()
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        self.fail_at = 3
        with self.assertRaises(TimeoutError):
            self.call()
        self.assertEqual(len(world.fx.store.growth_deliveries()), 1)
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT id,spec,started_at,baseline FROM practice_target').fetchall(), before)
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 9)

    def test_partial_batches_and_late_completed_old_targets_share_one_week_budget(self):
        from experience import World, iso
        pool = World.pool(spare=True)
        first, second = pool[:6], pool[6:12]
        world = self.native_world(pool=first)
        self.eligible = {f"song:{row['song_no']}:course:4" for row in world.rows}
        self.call('query')

        def play(cards):
            charts = {a['chart_id'] for a in cards}
            world.now += 120
            for row in world.rows:
                if f"song:{row['song_no']}:course:4" in charts:
                    row.update(stage_cnt=row['stage_cnt']+1, high_score=970000, best_score_rank=5,
                               clear_cnt=row['clear_cnt']+1, full_combo_cnt=row['full_combo_cnt']+1,
                               update_datetime=iso(world.now-20))
            world.publish(world.now-5)
            self.current, self.publication = world.fx.current, world.fx.publication

        def assert_budget(used, growth, exp, sand):
            with sqlite3.connect(world.path) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], used)
                self.assertEqual(conn.execute('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward').fetchone(), (growth, exp, sand))
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM weekly_reward_budget').fetchone()[0], 1)

        play(first[:3])
        self.pool = [dict(a, currentScore=820000, status='当前分数') for a in second]
        self.call()
        assert_budget(3, 25, 10, 10)
        self.assertEqual(sum(len(s.cards) for s in self.rendered[-2].sections), 3)
        self.assertTrue(all(c.done for section in self.rendered[-2].sections for c in section.cards))
        with sqlite3.connect(world.path) as conn:
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM practice_target WHERE status='offered'").fetchone()[0], 0)

        play(second)
        self.call()
        assert_budget(9, 75, 45, 35)
        # The old first batch was rotated away; its unfinished goals still count when completed later.
        play(first[3:])
        self.call()
        assert_budget(12, 100, 100, 80)
        self.call()  # neither another rotation nor repeated sync creates extra rewards
        assert_budget(12, 100, 100, 80)

    def test_three_completed_and_two_progressing_goals_are_distinct_and_only_verified_practice_is_paid(self):
        from experience import iso
        from test_native import action
        pool = [action(i) for i in (2, 10, 12)]
        pool += [dict(action(i), module='flag', kind='flag_jinya', goal='取得金雅', target=950000,
                      lifecycle=dict(field='best_score_rank', threshold=5)) for i in (1, 4)]
        world = self.native_world(pool=pool)
        self.call('query')
        world.now += 120
        for row in world.rows:
            if row['song_no'] in (2, 10, 12):
                row.update(stage_cnt=row['stage_cnt']+1, high_score=970000, update_datetime=iso(world.now-20))
            elif row['song_no'] in (1, 4):
                # Measurable score progress alone does not prove a newly completed practice.
                row.update(high_score=850000, update_datetime=iso(world.now-20))
        world.publish(world.now-5)
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call()
        result = self.rendered[-2]
        cards = [c for section in result.sections for c in section.cards]
        self.assertEqual(sum(c.done for c in cards), 3)
        self.assertEqual(sum(not c.done and c.progress.startswith('有进展') for c in cards), 2)
        self.assertTrue(all(c.progress in ('已达成目标', '已达成 · 金合格') for c in cards if c.done))
        self.assertTrue(all(not hasattr(c, 'rewarded') for c in cards))
        self.assertEqual(self.sent[-2:], [b'settlement', b'new'])
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 3)
            self.assertEqual(conn.execute('SELECT SUM(raw),SUM(exp),SUM(sand) FROM reward').fetchone(), (25, 10, 10))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_target WHERE status='completed' "
                "AND json_extract(spec,'$.behavior_category')='score_growth'").fetchone()[0], 3)
        previous = world.engine.rebuild(world.fx.player)
        self.call()
        self.assertEqual(world.engine.rebuild(world.fx.player), previous)
