"""Recommendation sheet -> native binding + real Publication/BatchStore -> evidence -> SQLite.

The sheet command builds the batch for the current score version and then calls
settle_for_sheet. No Makina command is typed anywhere in this file.
"""
import os
import sqlite3
import tempfile
import unittest

from experience import World
from test_native import action
from taiko_bot.makina.service import settle_for_sheet


class SheetSettlementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        self.world = World(temp.name)

    def sheet(self, player=None):
        w = self.world
        return settle_for_sheet(w.fx.reader, w.fx.actor, player or w.fx.player, w.engine, w.now)

    def sql(self, query):
        with sqlite3.connect(self.world.path) as db:
            return db.execute(query).fetchall()

    def test_the_first_sheet_starts_every_practice_and_the_next_one_pays_what_was_played(self):
        w = self.world
        self.assertEqual(self.sheet(), frozenset())
        issued = {chart for chart, in self.sql("SELECT json_extract(spec,'$.chart') FROM practice_target")}
        self.assertTrue(issued)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM practice_target WHERE baseline IS NULL'), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='MissionAccepted'"), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        w.play()
        # The new score version gets its own sheet before anything is settled.
        w.fx.offer([action(10), action(12)])
        paid = self.sheet()
        self.assertTrue(paid)
        self.assertLessEqual(paid, issued)
        completed = self.sql("SELECT id, json_extract(spec,'$.chart') FROM practice_target WHERE status='completed'")
        self.assertLessEqual({chart for _, chart in completed}, paid)
        for mission, _ in completed:
            self.assertGreaterEqual(self.sql(f'SELECT COUNT(*) FROM practice_event WHERE target_id={mission}')[0][0], 1)
        rewards = self.sql('SELECT COUNT(*) FROM reward')
        # Sending the same sheet again still marks the paid rows and pays nothing more.
        self.assertEqual(self.sheet(), paid)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), rewards)

    def test_a_sheet_for_another_account_neither_starts_nor_pays(self):
        w = self.world
        self.sheet()
        w.play()
        before = self.sql('SELECT id,status,baseline FROM practice_target ORDER BY id')
        self.assertEqual(self.sheet(player='20002'), frozenset())
        self.assertEqual(self.sql('SELECT id,status,baseline FROM practice_target ORDER BY id'), before)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertTrue(self.sheet())


if __name__ == '__main__':
    unittest.main()
