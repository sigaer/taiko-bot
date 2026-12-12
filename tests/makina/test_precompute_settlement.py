"""A burst may share recommendation work, never the player's evidence intervals."""
import os
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
from taiko_bot.portfolio import policy, service
from taiko_bot.portfolio.publications import catch_up, prepare_latest


class PrecomputeSettlement(unittest.TestCase):
    def test_observe_five_publications_then_settle_once_at_rotation(self):
        with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as tmp:
            w = World(tmp)
            fx = w.fx
            args = fx.batches, fx.userdata, fx.songs, fx.player
            owner = fx.reader, fx.actor, fx.player, w.engine
            sync_sheet_delivery(*owner, w.now)
            held = fx.store.held_sheet()
            ids = [a['actionId'] for a in held['displayActions']]

            def rewards():
                with sqlite3.connect(w.path) as db:
                    return db.execute('SELECT * FROM reward ORDER BY id').fetchall()

            def settle():
                return settle_for_sheet(*owner, w.now)

            w.now += 90
            w.publish(w.now - 5)
            w.play()
            earned = fx.publication['commitId']
            for _ in range(3):
                w.now += 90
                w.publish(w.now - 5)
            result = dict(catalogRevision='synthetic', coreVersion='qa', cohortRevision='qa',
                          modelVersions={}, scoringAssumption='', candidatePool=w.pool())
            with patch.object(policy, 'selected', return_value=policy.LEGACY), \
                    patch.object(service, 'calculate', return_value=result) as build:
                latest = catch_up(*args)
                self.assertEqual(build.call_count, 0)
                self.assertTrue(prepare_latest(*args, latest))
                self.assertEqual(fx.store.held_sheet(), held)
                self.assertEqual(rewards(), [])
                with fx.reader.grant(fx.actor) as grant:
                    progress = read(grant, w.path, held['batchId'], ids, w.now)
                self.assertTrue(any(p['state'] == 'achieved' for p in progress.values()))
                self.assertEqual(rewards(), [])
                self.assertEqual({e['sourceId'] for e in fx.store.events()
                                  if e['eventType'] == 'GoalAchieved'}, {earned})
                self.assertTrue(settle())
                paid = rewards()
                self.assertTrue(paid)
                settle()
                self.assertEqual(rewards(), paid)
                next_batch = service.query(fx.batches, fx.player, fx.publication, fx.current,
                                           fx.songs, w.now, 'rotate')
                self.assertEqual(build.call_count, 1)
                self.assertNotEqual(next_batch['batchId'], held['batchId'])
                self.assertEqual(fx.store.held_sheet(), held)
                self.assertEqual(rewards(), paid)
