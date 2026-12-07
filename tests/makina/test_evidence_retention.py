"""Score updates between two visits must not erase the history a practice reward is proven from.

Every writer collects a Source right before it publishes to it. The reader can
verify a goal across at most ``MAX_PUBLICATIONS`` receipts, each with its score
object. These tests update a synthetic player the way the writers do and check
what the next recommendation sheet can still pay.
"""
from io import BytesIO
import json
import os
import signal
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experience import World
from test_native import action
from taiko_bot.makina import native_history
from taiko_bot.makina.service import settle_for_sheet
from taiko_store import publication
from taiko_store.publication import PublicationStore
from taiko_store.retention import SCORE_EVIDENCE_GENERATIONS


class RetainedEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        self.world = World(temp.name)

    def sheet(self):
        w = self.world
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def sql(self, query):
        with sqlite3.connect(self.world.path) as db:
            return db.execute(query).fetchall()

    def update(self, *, played, **retention):
        """One score update in the writers' order: collect this Source, then publish."""
        w = self.world
        store = PublicationStore(w.fx.userdata, w.fx.player)
        with store.exclusive():
            store.collect(**retention)
        if played:
            w.play()
        else:
            w.now += 120
            w.publish(w.now - 5)

    def start(self):
        self.assertEqual(self.sheet(), frozenset())
        # Every practice is started against the score version this sheet was built from.
        self.assertTrue(self.sql('SELECT 1 FROM practice_target'))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_target WHERE baseline IS NULL'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_target WHERE status='completed'"), [(0,)])

    def next_sheet(self):
        # The new score version gets its own sheet before anything is settled.
        self.world.fx.offer([action(10), action(12)])
        return self.sheet()

    def assert_paid_once(self):
        paid = self.next_sheet()
        self.assertTrue(paid)
        completed = self.sql("SELECT id FROM practice_target WHERE status='completed'")
        self.assertTrue(completed)
        for target, in completed:
            self.assertGreaterEqual(self.sql(f'SELECT COUNT(*) FROM practice_event WHERE target_id={target}')[0][0], 1)
        rewards = self.sql('SELECT * FROM reward ORDER BY id')
        self.assertTrue(rewards)
        events = self.sql('SELECT COUNT(*) FROM practice_event')
        # Sending the same sheet again marks the same rows and pays nothing more.
        self.assertEqual(self.sheet(), paid)
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), rewards)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_event'), events)
        return paid

    def paid_for_one_update(self):
        """What the same play pays when the sheet is opened right after it."""
        other = RetainedEvidenceTests('paid_for_one_update')
        other.setUp()
        self.addCleanup(other.doCleanups)
        other.start()
        other.update(played=True, generations=SCORE_EVIDENCE_GENERATIONS)
        paid = other.next_sheet()
        return paid, other.sql('SELECT kind,entitlement,tier,raw,exp,sand,bond,reason FROM reward ORDER BY id')

    def test_five_updates_with_the_goal_reached_in_the_first_still_pay_once(self):
        self.start()
        for _ in range(5):
            self.update(played=True, generations=SCORE_EVIDENCE_GENERATIONS)
        self.assert_paid_once()

    def test_five_updates_with_the_goal_reached_in_the_last_still_pay_once(self):
        self.start()
        for index in range(5):
            self.update(played=index == 4, generations=SCORE_EVIDENCE_GENERATIONS)
        paid = self.assert_paid_once()
        # The four updates before the play change nothing about what it earns.
        self.assertEqual((paid, self.sql('SELECT kind,entitlement,tier,raw,exp,sand,bond,reason FROM reward ORDER BY id')),
                         self.paid_for_one_update())

    def test_as_many_updates_as_the_writers_retain_still_pay_once(self):
        # N retained generations prove a play N + 1 updates back, as the default pair proves three.
        self.start()
        for index in range(SCORE_EVIDENCE_GENERATIONS + 1):
            self.update(played=not index, generations=SCORE_EVIDENCE_GENERATIONS)
        self.assert_paid_once()

    def test_one_update_past_the_writers_retention_pays_nothing(self):
        self.start()
        for index in range(SCORE_EVIDENCE_GENERATIONS + 2):
            self.update(played=not index, generations=SCORE_EVIDENCE_GENERATIONS)
        self.assertEqual(self.next_sheet(), frozenset())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])

    def test_the_longest_walk_a_reader_accepts_still_pays_once_when_retained(self):
        self.start()
        for index in range(native_history.MAX_PUBLICATIONS):
            self.update(played=not index, generations=publication.MAX_GENERATIONS)
        self.assert_paid_once()

    def test_the_default_pair_still_proves_a_play_three_updates_back(self):
        self.start()
        for index in range(3):
            self.update(played=not index)
        self.assert_paid_once()

    def test_the_default_pair_has_reclaimed_the_proof_by_the_fourth_update(self):
        # Unchanged default behaviour, and the gap the writers' retention closes:
        # the receipt of the update that held the play is gone, so nothing is
        # certified and nothing is paid, however the current scores stand.
        self.start()
        for index in range(4):
            self.update(played=not index)
        self.assertEqual(self.next_sheet(), frozenset())
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_target WHERE status='completed'"), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_event'), [(0,)])


class WriterRetentionTests(unittest.TestCase):
    def test_the_store_bounds_are_the_readers_bounds(self):
        self.assertEqual(publication.MAX_GENERATIONS, native_history.MAX_PUBLICATIONS)
        self.assertEqual(publication.MAX_ANCESTOR_SCORE_BYTES, native_history.MAX_SCORE_BYTES)
        self.assertEqual(publication.DEFAULT_GENERATIONS, 2)
        self.assertIs(type(SCORE_EVIDENCE_GENERATIONS), int)
        self.assertTrue(publication.DEFAULT_GENERATIONS <= SCORE_EVIDENCE_GENERATIONS <= publication.MAX_GENERATIONS)

    def test_the_center_writer_asks_for_the_shared_retention_on_both_paths(self):
        from taiko_bot.runtime.player.center import userdata_storage
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as root:
            asked = []
            real = PublicationStore.collect
            def collect(store, **retention):
                asked.append(retention)
                return real(store, **retention)
            with patch.object(PublicationStore, 'collect', collect), \
                    patch.object(userdata_storage, '_save_userdata_locked') as save, \
                    patch.dict(os.environ, {'TAIKO_USERDATA_DIR': root}):
                userdata_storage.save_userdata('7', {}, source='wahlap')
                held = PublicationStore(root, '7')
                with held.exclusive():
                    userdata_storage.save_userdata('7', {}, source='hiroba', publication_store=held)
            self.assertEqual(save.call_count, 2)
            self.assertEqual(asked, [dict(generations=SCORE_EVIDENCE_GENERATIONS)] * 2)

    @unittest.skipUnless(hasattr(signal, 'SIGALRM'), 'the bridge needs SIGALRM')
    def test_the_bridge_asks_for_the_shared_retention_on_open_and_on_request(self):
        from taiko_store import bridge
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as root:
            messages = [dict(method='put', key='current', body='{"songs":[]}'), dict(method='publish'),
                        dict(method='collect'), dict(method='finish')]
            stdin = SimpleNamespace(buffer=BytesIO(b''.join(json.dumps(row).encode() + b'\n' for row in messages)))
            asked, replies = [], []
            real = PublicationStore.collect
            def collect(store, **retention):
                asked.append(retention)
                return real(store, **retention)
            handler = signal.getsignal(signal.SIGALRM)
            try:
                with patch.object(PublicationStore, 'collect', collect), patch.object(bridge, 'send', replies.append), \
                        patch.object(bridge, 'capture_current_measurement', lambda store: None), \
                        patch.object(sys, 'stdin', stdin), \
                        patch.object(sys, 'argv', ['bridge', '--root', root, '--identity', '7', '--mode', 'write']):
                    self.assertEqual(bridge.main(), 0)
            finally:
                signal.signal(signal.SIGALRM, handler)
            self.assertFalse([row for row in replies if 'error' in row])
            self.assertEqual(asked, [dict(generations=SCORE_EVIDENCE_GENERATIONS)] * 2)


if __name__ == '__main__':
    unittest.main()
