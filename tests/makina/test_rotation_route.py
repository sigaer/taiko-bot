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
        self.stack.enter_context(patch.object(route, 'shelf', lambda _:self.eligible))
        self.stack.enter_context(patch.object(route, 'query', self.query))
        self.stack.enter_context(patch.object(route, 'render_image', self.render))
        self.settle_patch = patch.object(route, '_settle_makina', self.settle)
        self.settle_patch.start()
        self.addCleanup(self.settle_patch.stop)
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

    def query(self, root, player, publication, current, songs, observed, *, operation, verify):
        self.trace.append('query/'+operation)
        return self.store.query(publication['commitId'], digest(current), current, self.material,
                                operation=operation, verify=verify, sequence=publication['sequence'])

    def render(self, sheet):
        self.rendered.append(sheet)
        self.assertTrue(all(len(s.cards)<=4 for s in sheet.sections))
        return b'settlement' if sheet.settlement else b'new'

    def settle(self, *args):
        self.trace.append('makina')
        return ()

    def call(self, operation='rotate', *, owner=True):
        private = SimpleNamespace(authorized_target=SimpleNamespace(actor='owner', principal='owner' if owner else 'other',
                                  user_id=self.player), current_failure=None, current=self.current)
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

    def test_real_makina_settles_once_across_repeated_rotations(self):
        from experience import World
        (self.root/'world').mkdir()
        world = World(self.root/'world')
        world.publish(world.now-30)  # fresh immutable batch with presentation fields
        self.player = world.fx.player
        self.store = world.fx.store
        self.current, self.publication = world.fx.current, world.fx.publication
        self.pool = [dict(a, currentScore=820000, status='当前分数') for a in world.pool()]
        self.eligible = {a['chart_id'] for a in self.pool}
        self.fake_entry.create_provider = lambda:world.fx.provider
        world.fx.provider.verify = lambda _:self.verify()
        self.fake_entry.helpers.get_identity_key = lambda **kw:world.fx.actor
        self.stack.enter_context(patch.object(self.route, 'locations', lambda:(world.fx.batches, world.fx.userdata, world.fx.songs)))
        self.stack.enter_context(patch.object(self.route, 'time', lambda:world.now))
        self.stack.enter_context(patch.dict(os.environ, {'TAIKO_MAKINA_STATE':str(world.path.parent)}))
        self.settle_patch.stop()
        self.call('query')
        world.play()
        self.current, self.publication = world.fx.current, world.fx.publication
        self.call()
        first = world.engine.rebuild(world.fx.player)
        self.assertGreater(first['exp'], 0)
        self.assertGreater(self.rendered[-2].rewards, 0)
        self.call()
        self.assertEqual(world.engine.rebuild(world.fx.player), first)
        with sqlite3.connect(world.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM mission').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 9)
