"""Publication coalescing, process-slot handoff and stale-result rejection."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import policy, service
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.monitor import PublicationMonitor
from taiko_bot.portfolio.precompute import PrecomputeQueue
from taiko_bot.portfolio.publications import catch_up, prepare_latest
from taiko_store.publication import PublicationStore
from test_batch_r21 import material, score


class Deadlines(unittest.TestCase):
    def test_first_deadline_is_bounded_and_per_player(self):
        with patch.dict(os.environ, {}, clear=True):
            now = 0
            queue = PrecomputeQueue(None, clock=lambda: now)
            queue.submit('other', (1, 'else'))
            for seq, now in enumerate((0, 8, 16, 24, 29), 1):
                queue.submit('p', (seq, str(seq)))
                self.assertEqual(queue.pending['p'].due, min(now + 10, 30))
            queue.submit('p', (3, 'old'))
            self.assertEqual(queue.pending['p'].version, (5, '5'))
            self.assertEqual(queue.pending['other'].due, 10)

    def test_configured_and_invalid_intervals(self):
        with patch.dict(os.environ, TAIKO_RECOMMENDATION_DEBOUNCE_SECONDS='4',
                        TAIKO_RECOMMENDATION_MAX_WAIT_SECONDS='7'):
            queue = PrecomputeQueue(None)
            self.assertEqual((queue.delay, queue.limit), (4, 7))
            for value in ('nan', 'inf', '0', '-1'):
                os.environ['TAIKO_RECOMMENDATION_MAX_WAIT_SECONDS'] = value
                with self.assertRaises(ValueError):
                    PrecomputeQueue(None)


class Preparation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        self.songs, self.root = base / 'songs', base / 'state'
        self.songs.mkdir()
        self.source = PublicationStore(base / 'userdata', '7')
        self.args = self.root, self.source.root, self.songs, '7'
        self.store = BatchStore(self.root, '7', makina_root=None)
        self.key = 'public-a'
        self.enterContext(patch.object(policy, 'selected', return_value=policy.R3))
        self.enterContext(patch.object(policy, 'material_key', side_effect=lambda *a: self.key))
        self.enterContext(patch.object(service, 'shelf', return_value=None))
        self.build = self.enterContext(patch.object(service, 'calculate', return_value=self.pool()))
        self.publish(900000)
        first = service.query(self.root, '7', self.publication, self.current, self.songs, 100)
        self.store.deliver(first['batchId'], ['pb-1'], record_sheet=True)
        self.held = self.store.held_sheet()
        self.build.reset_mock()

    def pool(self):
        return dict(material(), policyVersion=policy.R3)

    def publish(self, value, *, stages=3):
        current = score(value)
        current["songs"][0]["stage_cnt"] = stages
        with self.source.exclusive():
            self.source.commit({'current': json.dumps(current).encode()})
            self.publication = self.source.reader().publication
            self.current = self.source.reader().decoded()
        return self.publication['commitId']

    def rotate(self):
        return service.query(self.root, '7', self.publication, self.current, self.songs, 100,
                             'rotate', previous_families={'1'})

    def prepared(self):
        with sqlite3.connect(self.store.path, timeout=.1) as db:
            return db.execute('SELECT count(*) FROM prepared_pool').fetchone()[0]

    async def test_five_updates_one_pool_with_intermediate_completion_and_restart(self):
        watcher = PublicationMonitor(*self.args[:3])
        watcher.queue.delay = .2
        await watcher.start()
        try:
            commits = [self.publish(v) for v in (910000, 950000, 920000, 950000, 960000)]
            async with asyncio.timeout(5):
                while not self.prepared():
                    await asyncio.sleep(.01)
        finally:
            await watcher.close()
        self.assertEqual(self.build.call_count, 1)
        self.assertEqual(self.build.call_args.args[2], commits[-1])
        self.assertEqual(self.store.held_sheet(), self.held)
        self.assertEqual([e['sourceId'] for e in self.store.events() if e['eventType']=='GoalAchieved'], [commits[1]])
        with self.store._transaction(read=True) as db:
            row = db.execute('SELECT baseline FROM publication_head').fetchone()
            self.assertEqual(json.loads(row[0])['song:1:course:4']['counterFloor']['high_score'], 960000)
        self.assertTrue(prepare_latest(*self.args, catch_up(*self.args)))
        batch = self.rotate()
        self.assertEqual(batch['playerSnapshotId'], commits[-1])
        self.assertEqual(self.prepared(), 0)
        self.assertEqual(self.build.call_count, 1)
        self.assertEqual(self.store.held_sheet(), self.held)

    async def test_rotation_promotes_during_debounce_and_does_not_repeat_after_deadline(self):
        watcher = PublicationMonitor(*self.args[:3])
        await watcher.start()
        try:
            self.publish(920000)
            async with asyncio.timeout(3):
                while '7' not in watcher.queue.pending:
                    await asyncio.sleep(.01)
            self.assertFalse(self.build.called)
            version = watcher.queue.pending['7'].version
            self.rotate()
            prepare_latest(*self.args, version)
            self.assertEqual(self.build.call_count, 1)
            self.assertEqual(self.prepared(), 0)
        finally:
            await watcher.close()

    def blocking(self):
        started, finish = Event(), Event()
        def build(*a, **kw):
            started.set()
            self.assertTrue(finish.wait(5))
            return self.pool()
        self.build.side_effect = build
        return started, finish

    def test_running_build_shares_with_foreground_and_holds_no_sqlite_writer(self):
        self.publish(920000)
        version = catch_up(*self.args)
        started, finish = self.blocking()
        waiting = Event()
        original = service._calculation_slot

        @contextmanager
        def slot(root):
            if service._INTERACTIVE.get():
                waiting.set()
            with original(root):
                yield

        with patch.object(service, '_calculation_slot', slot), ThreadPoolExecutor(2) as executor:
            future = executor.submit(prepare_latest, *self.args, version)
            try:
                self.assertTrue(started.wait(3))
                rotation = executor.submit(self.rotate)
                self.assertTrue(waiting.wait(3))
                with sqlite3.connect(self.store.path, timeout=.1) as db:
                    db.execute('BEGIN IMMEDIATE')
                self.assertEqual(self.store.held_sheet(), self.held)
            finally:
                finish.set()
            self.assertTrue(future.result(timeout=3))
            self.assertEqual(rotation.result(timeout=3)['playerSnapshotId'], version[1])
        self.assertEqual(self.build.call_count, 1)

    def test_new_native_commit_rejects_running_result_even_before_observer_runs(self):
        self.publish(910000)
        stale = catch_up(*self.args)
        started, finish = self.blocking()
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(prepare_latest, *self.args, stale)
            try:
                self.assertTrue(started.wait(3))
                latest = self.publish(960000)
            finally:
                finish.set()
            self.assertFalse(future.result(timeout=3))
        self.assertEqual(self.prepared(), 0)
        newest = catch_up(*self.args)
        self.assertTrue(prepare_latest(*self.args, newest))
        self.assertFalse(prepare_latest(*self.args, stale))
        self.assertEqual(self.rotate()['playerSnapshotId'], latest)
        self.assertEqual(self.build.call_count, 2)

    def test_recheck_material_before_commit_and_rebuild_on_catalog_change(self):
        self.publish(930000)
        version = catch_up(*self.args)
        def changed(*a, **kw):
            self.key = 'public-b'
            return self.pool()
        self.build.side_effect = changed
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            prepare_latest(*self.args, version)
        self.assertEqual(self.prepared(), 0)
        self.build.side_effect = None
        prepare_latest(*self.args, version)
        self.key = 'public-c'
        self.assertEqual(self.rotate()['materialKey'], self.key)
        self.assertEqual(self.build.call_count, 3)

    def test_failed_foreground_verification_keeps_prepared_result_and_original_receipt(self):
        self.publish(925000)
        prepare_latest(*self.args, catch_up(*self.args))
        checks = iter((None, PermissionError('lost authorization')))
        def verify():
            if error := next(checks):
                raise error
        with self.assertRaises(PermissionError):
            service.query(self.root, '7', self.publication, self.current, self.songs, 100, 'rotate', verify)
        self.assertEqual(self.prepared(), 1)
        self.assertEqual(self.store.held_sheet(), self.held)
        self.rotate()
        self.assertEqual(self.build.call_count, 1)

    def test_queued_background_version_is_discarded_before_worker_starts(self):
        self.publish(910000)
        old = catch_up(*self.args)
        queued = Event()
        original = service._calculation_slot

        @contextmanager
        def slot(root):
            queued.set()
            with original(root):
                yield

        with patch.object(service, '_calculation_slot', slot), patch.object(service, 'BACKGROUND_RETRY', .01), \
                ThreadPoolExecutor(1) as executor:
            with original(self.root):
                waiting = executor.submit(prepare_latest, *self.args, old)
                self.assertTrue(queued.wait(3))
                self.publish(930000)
                latest = catch_up(*self.args)
            self.assertFalse(waiting.result(timeout=3))
        self.assertFalse(self.build.called)
        prepare_latest(*self.args, latest)
        self.assertEqual(self.build.call_count, 1)
        self.assertEqual(self.build.call_args.args[2], latest[1])

    def test_completed_pool_and_direct_selection_have_identical_order_and_goals(self):
        self.publish(945000)
        prepare_latest(*self.args, catch_up(*self.args))
        prepared = self.rotate()
        other = self.root.parent / 'control'
        direct = service.query(other, '7', self.publication, self.current, self.songs, 100, 'rotate',
                               previous_families={'1'})
        for name in ('candidatePool', 'activeActions', 'displayActions', 'rotationState'):
            self.assertEqual(prepared[name], direct[name])
        self.assertEqual(self.build.call_count, 2)

    def test_expired_evidence_forces_fresh_pool(self):
        self.publish(910000)
        version = catch_up(*self.args)
        result = self.pool()
        result['candidatePool'][0]['evidence']['details']['evidenceValidUntil'] = '2026-12-10T01:00:00+00:00'
        self.build.return_value = result
        with patch('taiko_bot.portfolio.batch._time', return_value='2026-12-10T00:00:00+00:00'):
            prepare_latest(*self.args, version)
        self.build.return_value = self.pool()
        with patch('taiko_bot.portfolio.batch._time', return_value='2026-12-10T02:00:00+00:00'):
            self.rotate()
        self.assertEqual(self.build.call_count, 2)

    def test_worker_failure_keeps_observations_recoverable_after_restart(self):
        self.publish(960000)
        version = catch_up(*self.args)
        self.build.side_effect = RuntimeError('worker unavailable')
        with self.assertRaises(RuntimeError):
            prepare_latest(*self.args, version)
        self.assertEqual(self.prepared(), 0)
        self.assertEqual(self.store.held_sheet(), self.held)
        events = self.store.events()
        self.build.side_effect = None
        self.assertTrue(prepare_latest(*self.args, catch_up(*self.args)))
        self.assertEqual(self.store.events(), events)
        self.assertEqual(self.prepared(), 1)

    def test_every_counter_increment_is_observed_once_including_after_completion(self):
        commits = [self.publish(900000 + 20000 * n, stages=3 + n) for n in range(1, 6)]
        for _ in range(2):
            catch_up(*self.args)
        events = self.store.events()
        self.assertEqual([e['sourceId'] for e in events if e['eventType'] == 'GoalAchieved'], [commits[2]])
        self.assertEqual([(e['sourceId'], e['payload']['sourceIntervalAttempts']) for e in events
                          if e['eventType'] == 'AttemptRecorded'], [(c, 1) for c in commits])
        self.assertFalse(self.build.called)
