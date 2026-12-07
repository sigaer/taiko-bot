"""A new acknowledged sheet requires a new play, even when its old goal completed."""
import os
import sqlite3
import tempfile
import unittest

from experience import World
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery


class SheetRoundProgressTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.world = World(folder.name)
        self.sync()

    def sync(self):
        w = self.world
        sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def settle(self):
        w = self.world
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def redeliver(self):
        w = self.world
        w.fx.offer(w.pool())
        w.deliver()
        self.sync()

    def progress(self):
        w = self.world
        with w.fx.reader.grant(w.fx.actor) as grant:
            held = grant._batch.held_sheet()
            actions = {a['actionId']: a for a in held['displayActions'] if a['module'] == 'specialist'}
            facts = read(grant, w.path, held['batchId'], list(actions), w.now)
        self.assertTrue(facts)
        return facts

    def ledger(self):
        with sqlite3.connect(self.world.path) as conn:
            return tuple(conn.execute(query).fetchall() for query in (
                'SELECT id,status,started_at,baseline,completed_at FROM practice_target ORDER BY id',
                'SELECT * FROM practice_event ORDER BY id', 'SELECT * FROM reward ORDER BY id'))

    def test_completed_old_goal_does_not_complete_a_new_sheet_or_change_its_ledger(self):
        w = self.world
        w.play()
        self.settle()
        self.assertTrue(all(f['state'] == 'achieved' for f in self.progress().values()))
        before = self.ledger()
        for _ in range(3):
            w.now += 60
            self.redeliver()
            for _ in range(2):
                self.assertTrue(all(f['state'] == 'pending' for f in self.progress().values()))
                self.settle()
            after = self.ledger()
            self.assertEqual(after[0][:len(before[0])], before[0])
            self.assertEqual(after[1:], before[1:])
            before = after

    def test_delayed_old_completion_after_new_delivery_is_not_new_attendance(self):
        w = self.world
        w.play()
        w.now += 60
        self.redeliver()
        self.settle()
        self.assertTrue(all(f['state'] == 'pending' for f in self.progress().values()))

    def test_new_play_after_redelivery_completes_the_sheet_before_and_after_settlement(self):
        w = self.world
        w.play()
        self.settle()
        w.now += 60
        self.redeliver()
        w.play()
        self.assertTrue(all(f['state'] == 'achieved' for f in self.progress().values()))
        self.settle()
        before = self.ledger()
        # Stored native play proofs still support this sheet after the chart
        # cursor advances and the original continuous goal is already completed.
        self.assertTrue(all(f['state'] == 'achieved' for f in self.progress().values()))
        self.assertEqual(self.ledger(), before)

    def test_no_play_score_publication_after_redelivery_never_completes_it(self):
        w = self.world
        w.play()
        self.settle()
        w.now += 60
        self.redeliver()
        w.now += 120
        w.publish(w.now - 5)
        self.settle()
        self.assertTrue(all(f['state'] == 'pending' for f in self.progress().values()))

