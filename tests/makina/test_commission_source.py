"""Settle a goal pinned earlier against the assignment in its issuing batch."""
import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.portfolio.batch import BatchStore


class CommissionSourceTests(unittest.TestCase):
    def accept(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        world = World(temp.name)
        asyncio.run(world.command('我的真希奈'))
        with sqlite3.connect(world.path) as db:
            mid, raw = db.execute("SELECT id,spec FROM practice_target WHERE json_extract(spec,'$.category')='score_growth' "
                                  "ORDER BY id LIMIT 1").fetchone()
            # Pinning is no longer offered; this is a row a player pinned while it was.
            db.execute("UPDATE practice_target SET status='accepted' WHERE id=?", (mid,))
        world.play()
        return world, mid, json.loads(raw)['action']

    def test_lost_original_source_never_completes_an_accepted_commission(self):
        for loss in ('config', 'file', 'batch', 'revision', 'assignment', 'revocations', 'cache'):
            with self.subTest(loss=loss):
                w, mid, old = self.accept()
                if loss == 'config':
                    w.fx.reader.batches = None
                elif loss == 'cache':
                    for receipt in (w.fx.root / 'makina/recommendation-displays').glob('*/*.json'):
                        receipt.unlink()
                elif loss == 'file':
                    w.fx.store.path.unlink()
                else:
                    # Even a new matching current batch cannot vouch for the old one.
                    w.fx.offer(w.pool())
                    with sqlite3.connect(w.fx.store.path) as owner:
                        if loss == 'batch':
                            owner.execute("DELETE FROM batches WHERE id=?", (old['batchId'],))
                        elif loss == 'assignment':
                            owner.execute("UPDATE batches SET state=json_set(state,'$.assignedIds',json('[]')) "
                                          "WHERE id=?", (old['batchId'],))
                        elif loss == 'revision':
                            owner.execute("UPDATE batches SET material=json_remove(material,'$.catalogRevision') WHERE id=?",
                                          (old['batchId'],))
                        else:
                            owner.execute("UPDATE batches SET state=json_remove(state,'$.invalidated') WHERE id=?",
                                          (old['batchId'],))
                asyncio.run(w.command('真希奈 结算'))
                with sqlite3.connect(w.path) as db:
                    status, reason = db.execute("SELECT status,reason FROM practice_target WHERE id=?", (mid,)).fetchone()
                    self.assertIn(status, ('accepted', 'invalid'))
                    self.assertNotEqual(status, 'completed')
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM reward").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_event WHERE kind='goal'").fetchone()[0], 0)

    def test_owner_read_error_rolls_back_and_original_assignment_survives_new_batch(self):
        w, mid, old = self.accept()
        w.fx.offer(w.pool())
        with patch.object(BatchStore, 'makina_action_statuses', side_effect=sqlite3.OperationalError('busy')):
            with self.assertRaises(sqlite3.OperationalError):
                asyncio.run(w.command('真希奈 结算'))
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute("SELECT status FROM practice_target WHERE id=?", (mid,)).fetchone()[0], 'accepted')
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reward").fetchone()[0], 0)
        asyncio.run(w.command('真希奈 结算'))
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute("SELECT status FROM practice_target WHERE id=?", (mid,)).fetchone()[0], 'completed')
            self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_event WHERE target_id=? AND kind='goal'", (mid,)).fetchone()[0], 1)
