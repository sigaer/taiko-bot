"""A legacy writer advances batches while the new observation checkpoint is dormant."""
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
from taiko_bot.portfolio import policy, service
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.publications import catch_up, prepare_latest
from taiko_store.publication import PublicationError, PublicationStore


# In release QA run the actual installed predecessor. In ordinary CI copy only
# its batch row from a fresh database, leaving both newer tables untouched.
LEGACY = """
import json, sys
from importlib.metadata import version
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.acceptance import digest
assert version('taiko-bot') == '0.44.4'
root, player, publication, current, material = json.load(sys.stdin)
BatchStore(root, player).query(publication['commitId'], digest(current), current, lambda: material,
                              sequence=publication['sequence'], operation='rotate')
"""


class RecommendationRollback(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(folder.cleanup)
        self.w = w = World(folder.name)
        self.fx = fx = w.fx
        self.enterContext(patch.dict(os.environ, TAIKO_MAKINA_STATE=str(w.path.parent)))
        self.owner = fx.reader, fx.actor, fx.player, w.engine
        sync_sheet_delivery(*self.owner, w.now)
        self.args = fx.batches, fx.userdata, fx.songs, fx.player
        self.material = dict(catalogRevision='qa', coreVersion='qa', cohortRevision='qa',
                             modelVersions={}, scoringAssumption='', candidatePool=w.pool())
        self.enterContext(patch.object(policy, 'selected', return_value=policy.LEGACY))
        self.enterContext(patch.object(service, 'calculate', return_value=self.material))
        w.play()
        self.second = catch_up(*self.args)
        self.assertTrue(prepare_latest(*self.args, self.second))
        self.assertEqual(self.counts(), (1, 1))

    def counts(self):
        with sqlite3.connect(self.fx.store.path) as db:
            return tuple(db.execute('SELECT count(*) FROM ' + name).fetchone()[0]
                         for name in ('publication_head', 'prepared_pool'))

    def legacy(self):
        fx = self.fx
        python = os.getenv('TAIKO_QA_0444_PYTHON')
        if python:
            subprocess.run([python, '-IB', '-c', LEGACY], check=True, timeout=20,
                           input=json.dumps([str(fx.batches), fx.player, fx.publication, fx.current,
                                             self.material]).encode())
        else:
            scratch = BatchStore(fx.root / 'legacy', fx.player, makina_root=None)
            from taiko_bot.portfolio.acceptance import digest
            scratch.query(fx.publication['commitId'], digest(fx.current), fx.current,
                          lambda: self.material, sequence=fx.publication['sequence'])
            with sqlite3.connect(fx.store.path) as db:
                db.execute('ATTACH DATABASE ? AS legacy', (str(scratch.path),))
                db.execute('INSERT INTO batches SELECT * FROM legacy.batches')
        self.assertEqual(self.counts(), (1, 1))

    def update(self):
        self.w.now += 100
        self.w.publish(self.w.now - 5)
        return self.fx.publication['sequence'], self.fx.publication['commitId']

    def rotate(self):
        fx = self.fx
        return service.query(fx.batches, fx.player, fx.publication, fx.current, fx.songs, self.w.now, 'rotate')

    def test_rollback_then_reupgrade_does_not_replay_rewards_or_lose_sheet(self):
        third = self.update()
        self.legacy()
        store = self.fx.store
        events, receipt = store.events(), store.held_receipt()
        self.assertTrue(any(e['eventType'] == 'GoalAchieved' for e in events))
        self.assertTrue(settle_for_sheet(*self.owner, self.w.now))
        with sqlite3.connect(self.w.path) as db:
            db.execute("INSERT OR REPLACE INTO practice_preferences VALUES(?, '皇冠', '轻松', ?)",
                       (self.fx.player, self.w.now))
            rewards = db.execute('SELECT * FROM reward ORDER BY id').fetchall()
        self.assertTrue(rewards)
        self.assertEqual(store.cursor(), third)
        self.assertIsNone(store.pending_publication())
        for _ in range(2):
            self.assertIsNone(catch_up(*self.args))
            self.assertEqual(self.counts(), (0, 0))
            self.assertEqual(store.events(), events)
            self.assertEqual(store.held_receipt(), receipt)
            settle_for_sheet(*self.owner, self.w.now)
        rotated = self.rotate()
        self.assertEqual(rotated['playerSnapshotId'], third[1])
        self.assertEqual(rotated['rotationState']['practicePreferences'], dict(focus='皇冠', intensity='轻松'))
        fourth = self.update()
        self.assertEqual(catch_up(*self.args), fourth)
        self.assertEqual(self.rotate()['playerSnapshotId'], fourth[1])
        self.assertEqual(store.held_receipt(), receipt)
        with sqlite3.connect(self.w.path) as db:
            self.assertEqual(db.execute('SELECT * FROM reward ORDER BY id').fetchall(), rewards)
            self.assertEqual(db.execute('SELECT * FROM practice_preferences').fetchall(),
                             [(self.fx.player, '皇冠', '轻松', self.w.now - 100)])

    def test_legacy_consumed_same_publication(self):
        self.legacy()
        self.assertIsNone(catch_up(*self.args))
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.rotate()['playerSnapshotId'], self.second[1])

    def test_conflicting_same_sequence_and_wrong_fingerprint_are_not_repaired(self):
        self.legacy()
        for column in ('snapshot', 'fingerprint'):
            with sqlite3.connect(self.fx.store.path) as db:
                original = db.execute('SELECT ' + column + ' FROM publication_head').fetchone()[0]
                db.execute('UPDATE publication_head SET ' + column + "='wrong'")
            with self.assertRaises((ValueError, PublicationError)):
                catch_up(*self.args)
            self.assertEqual(self.counts(), (1, 1))
            with sqlite3.connect(self.fx.store.path) as db:
                db.execute('UPDATE publication_head SET ' + column + '=?', (original,))

    def test_newer_batch_on_a_fork_does_not_discard_state(self):
        self.update()
        self.legacy()
        with sqlite3.connect(self.fx.store.path) as db:
            db.execute("UPDATE batches SET snapshot=? WHERE sequence=?", ('a'*32, self.fx.publication['sequence']))
        with self.assertRaises(PublicationError):
            catch_up(*self.args)
        self.assertEqual(self.counts(), (1, 1))

    def test_gc_keeps_the_parent_link_even_when_the_checkpoint_has_been_collected(self):
        self.update()
        self.legacy()
        fourth = self.update()
        source = PublicationStore(self.fx.userdata, self.fx.player)
        with source.exclusive():
            source.collect()
        self.assertEqual(catch_up(*self.args), fourth)
        self.assertEqual(self.rotate()['playerSnapshotId'], fourth[1])

    def test_archived_parents_recover_a_longer_rollback(self):
        self.update()
        self.legacy()
        for _ in range(4):
            newest = self.update()
        source = PublicationStore(self.fx.userdata, self.fx.player)
        with source.exclusive():
            source.collect()
        self.assertEqual(catch_up(*self.args), newest)
        self.assertEqual(self.rotate()['playerSnapshotId'], newest[1])

    def test_broken_parent_or_score_fingerprint_preserves_checkpoint_and_pool(self):
        self.update()
        self.legacy()
        with sqlite3.connect(self.fx.store.path) as db:
            db.execute("UPDATE publication_head SET snapshot=?", ('b'*32,))
        with self.assertRaises(PublicationError):
            catch_up(*self.args)
        self.assertEqual(self.counts(), (1, 1))
        with sqlite3.connect(self.fx.store.path) as db:
            db.execute("UPDATE publication_head SET snapshot=?", (self.second[1],))
            db.execute("UPDATE batches SET fingerprint='wrong' WHERE sequence=?", (self.fx.publication['sequence'],))
        with self.assertRaises(PublicationError):
            catch_up(*self.args)
        self.assertEqual(self.counts(), (1, 1))

    def test_direct_rotation_validates_before_retiring_the_observation(self):
        latest = self.update()
        self.legacy()
        with self.assertRaisesRegex(ValueError, 'conflicting publication identity'):
            self.fx.store.query(latest[1], 'wrong', self.fx.current, self.fail, sequence=latest[0])
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.rotate()['playerSnapshotId'], latest[1])
        self.assertEqual(self.counts(), (0, 0))
