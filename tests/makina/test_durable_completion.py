"""GC independence, old-gap recovery and exactly-once economic settlement."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from experience import World, iso
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.service import settle_for_sheet
from taiko_store.publication import PublicationStore
from taiko_store import practice_evidence


class DurableCompletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(self.temp.cleanup)
        self.w = World(self.temp.name)

    def sheet(self):
        w = self.w
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def sql(self, query, *args):
        with sqlite3.connect(self.w.path) as conn:
            return conn.execute(query, args).fetchall()

    def gc(self):
        store = PublicationStore(self.w.fx.userdata, self.w.fx.player)
        with store.exclusive():
            store.collect()  # deliberately use the original TWO-generation policy
        return store

    def advance(self, count):
        for _ in range(count):
            self.gc()
            self.w.now += 100
            self.w.publish(self.w.now-5)

    def test_scoped_journal_completes_after_gc_and_more_than_32_publications(self):
        self.sheet()
        frozen = self.sql('SELECT id,spec,baseline,started_at FROM practice_target ORDER BY id')
        self.w.play()
        self.advance(40)
        self.assertTrue(self.sheet())
        self.assertGreater(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'")[0][0], 0)
        self.assertEqual(self.sql('SELECT id,spec,baseline,started_at FROM practice_target ORDER BY id'), frozen)
        store = self.gc()
        self.assertLessEqual(len(list(store.commits.glob('*.json'))), 2)
        with sqlite3.connect(practice_evidence._path(store)) as conn:
            self.assertGreater(conn.execute('SELECT count(*) FROM receipt').fetchone()[0], 32)
            scopes = {row[0] for row in conn.execute('SELECT DISTINCT chart FROM chart')}
            self.assertNotIn('song:22:course:4', scopes)
        before = self.sql('SELECT * FROM reward ORDER BY id')
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), before)

    def test_goal_completed_before_later_counter_reset_survives_gc(self):
        self.sheet()
        self.w.play()
        self.advance(3)
        for row in self.w.rows:
            row.update(high_score=820000,stage_cnt=1,best_score_rank=4,full_combo_cnt=0,clear_cnt=0)
        self.w.now += 100
        self.w.publish(self.w.now-5)
        self.advance(35)
        self.sheet()
        self.assertGreater(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'")[0][0], 0)
        self.assertTrue(self.sql("SELECT detail FROM practice_event WHERE kind='goal'"))

    def test_late_acknowledgement_uses_journal_without_a_prior_growth_cursor(self):
        self.w.play()
        self.advance(35)
        self.assertTrue(self.sheet())
        self.assertEqual(self.sql('SELECT count(*) FROM practice_pending_goal'), [(0,)])

    def test_multiple_missed_weeks_use_source_weeks_and_do_not_double_pay(self):
        self.sheet()
        self.w.play()
        self.advance(15)
        self.w.now += 14*86400
        self.w.play()
        self.advance(20)
        self.sheet()
        self.assertEqual(self.sql('SELECT count(DISTINCT week) FROM weekly_reward_opportunity'), [(2,)])
        before = self.sql('SELECT * FROM reward ORDER BY id')
        self.w.now += 7*86400
        self.sheet()
        after = self.sql('SELECT * FROM reward ORDER BY id')
        self.assertEqual([r for r in after if r[11] == 0], [r for r in before if r[11] == 0])

    def test_checkpoint_failure_stops_collection_before_deleting_receipts(self):
        self.advance(3)
        store = PublicationStore(self.w.fx.userdata, self.w.fx.player)
        before = {p.name:p.read_bytes() for p in store.commits.glob('*.json')}
        with store.exclusive(), patch('taiko_store.practice_evidence.checkpoint', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                store.collect()
        self.assertEqual({p.name:p.read_bytes() for p in store.commits.glob('*.json')}, before)

    def test_duplicate_identical_rows_remain_ambiguous_in_journal(self):
        self.sheet()
        self.w.play()
        self.w.rows.append(dict(self.w.rows[1]))
        self.w.now += 100
        self.w.publish(self.w.now-5)
        self.advance(35)
        with self.w.fx.reader.grant(self.w.fx.actor) as grant:
            # The final snapshot is also ambiguous; durable projection must not
            # remove identical duplicates when coalescing physical alias scopes.
            from taiko_bot.makina.evidence import capture_many
            self.assertEqual(capture_many(grant, {'song:2:course:4'})['song:2:course:4']['state'], 'ambiguous')

    def test_old_gap_single_play_recovers_and_concurrent_retries_pay_once(self):
        self.sheet()
        self.w.play()
        self.w.now += 100
        self.w.publish(self.w.now-5)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(lambda _: self.sheet(), range(3)))
        self.assertGreater(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'")[0][0], 0)
        self.assertEqual(self.sql('SELECT max(n) FROM (SELECT count(*) n FROM weekly_reward_opportunity GROUP BY player,week,chart)'), [(1,)])
        self.assertEqual(self.sql('SELECT max(n) FROM (SELECT count(*) n FROM reward GROUP BY player,week,entitlement)'), [(1,)])

    def test_old_gap_without_play_clock_completes_numerical_goals_without_award(self):
        self.sheet()
        for row in self.w.rows:
            row.update(stage_cnt=row['stage_cnt']+2,high_score=970000,best_score_rank=5,
                       full_combo_cnt=row['full_combo_cnt']+1,update_datetime=None)
        self.w.now += 100
        self.w.publish(self.w.now-5)
        self.w.now += 100
        self.w.publish(self.w.now-5)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.sheet()
        self.assertGreater(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'")[0][0], 0)
        self.assertEqual(self.sql('SELECT count(*) FROM reward'), [(0,)])
        self.assertEqual(self.sql('SELECT count(*) FROM weekly_reward_opportunity'), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM practice_target WHERE status='completed' AND json_extract(spec,'$.behavior_category')='specialist'"), [(0,)])
        self.assertEqual(self.sql("SELECT DISTINCT reward_week FROM practice_event WHERE kind='goal'"), [(None,)])

    def test_counter_regression_does_not_get_endpoint_completion(self):
        self.sheet()
        self.w.play()
        for row in self.w.rows:
            row['stage_cnt'] = 1
        self.w.now += 100
        self.w.publish(self.w.now-5)
        with patch.object(NativeGrant, 'evidence_series', return_value=None):
            self.sheet()
        self.assertEqual(self.sql("SELECT count(*) FROM practice_target WHERE status='completed' AND json_extract(baseline,'$.record.stage_cnt')>0"), [(0,)])

    def test_source_identity_conflict_never_recovers_or_awards(self):
        self.sheet()
        self.w.play()
        payload = dict(self.w.fx.current)
        payload['_meta'] = dict(payload['_meta'], source_account='another-account')
        self.w.fx.publish(payload)
        from taiko_bot.makina.native import NativeReadError
        with self.assertRaises(NativeReadError):
            self.sheet()
        self.assertEqual(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'"), [(0,)])

    def test_durable_goal_event_keeps_original_observations_after_gc(self):
        self.sheet()
        self.w.play()
        self.advance(35)
        self.sheet()
        details = self.sql("SELECT detail FROM practice_event WHERE kind='goal'")
        self.assertTrue(details)
        for (raw,) in details:
            proof = json.loads(raw)
            self.assertIn('goal_baseline', proof)
            self.assertIn('previous_observation', proof)
            self.assertIn('current_observation', proof)

    def test_journal_checksum_corruption_is_rejected(self):
        self.sheet()
        self.w.play()
        store = self.gc()
        with sqlite3.connect(practice_evidence._path(store)) as conn:
            conn.execute("UPDATE chart SET rows='[]'")
        with store.shared():
            result = practice_evidence.read(store, 1, '0'*32, self.w.fx.publication['sequence'], {'song:2:course:4'})
        self.assertIsNone(result)

    def test_existing_target_enrollment_preserves_ledger_and_publication(self):
        from taiko_bot.makina.evidence_enrollment import existing
        self.sheet()
        store = PublicationStore(self.w.fx.userdata,self.w.fx.player)
        practice_evidence._path(store).unlink()
        before = self.sql('SELECT id,spec,baseline,started_at,status FROM practice_target ORDER BY id')
        committed = (store.base/'committed.json').read_bytes()
        preview = existing(self.w.path,self.w.fx.userdata,self.w.fx.songs)
        self.assertEqual(preview['players'],1)
        self.assertFalse(practice_evidence._path(store).exists())
        applied = existing(self.w.path,self.w.fx.userdata,self.w.fx.songs,apply=True)
        self.assertEqual(applied['charts'],preview['charts'])
        self.assertTrue(practice_evidence._path(store).is_file())
        self.assertEqual((store.base/'committed.json').read_bytes(),committed)
        self.assertEqual(self.sql('SELECT id,spec,baseline,started_at,status FROM practice_target ORDER BY id'),before)

    def test_post_goal_hiroba_proofs_survive_more_than_32_updates_and_gc(self):
        hiroba_root = Path(self.temp.name)/'hiroba'
        hiroba_root.mkdir()
        self.w = World(hiroba_root,source='hiroba')
        self.sheet()
        # Establish a fresh post-delivery source capture before counting play.
        self.w.now += 100
        self.w.publish(self.w.now-5)
        self.sheet()
        self.w.play()
        self.advance(35)
        self.assertTrue(self.sheet())
        self.assertGreater(self.sql("SELECT count(*) FROM practice_target WHERE status='completed'")[0][0],0)

    def test_failed_settlement_rolls_back_completions_rewards_and_can_retry(self):
        self.sheet()
        self.w.play()
        self.advance(35)
        frozen = self.sql('SELECT id,status,completed_at FROM practice_target ORDER BY id')
        with self.w.fx.reader.grant(self.w.fx.actor) as grant:
            calls = []
            def validate():
                calls.append(1)
                if len(calls)==2:
                    raise RuntimeError('lost authorization at commit')
                grant.verify()
            with self.assertRaises(RuntimeError):
                self.w.engine.execute(grant,now=self.w.now,validate=validate)
        self.assertEqual(self.sql('SELECT id,status,completed_at FROM practice_target ORDER BY id'),frozen)
        self.assertEqual(self.sql('SELECT count(*) FROM reward'),[(0,)])
        self.assertTrue(self.sheet())

    def test_source_lifecycle_backup_restores_durable_journal_idempotently(self):
        from taiko_store.backup import export_source_backup, restore_source_backup, purge_backup_archives
        self.sheet()
        self.w.play()
        store = self.gc()
        with store.exclusive():
            metadata = export_source_backup(store,'b'*32)
            self.assertIn('practiceEvidence',metadata)
            before = practice_evidence._path(store).read_bytes()
            store.commit({'current':None},replace_history=True)
            purge_backup_archives(store,'b'*32)
            self.assertFalse(practice_evidence._path(store).exists())
            restore_source_backup(store,'b'*32,transaction_id='c'*32)
            self.assertEqual(practice_evidence._path(store).read_bytes(),before)
            restore_source_backup(store,'b'*32,transaction_id='c'*32)
            self.assertEqual(practice_evidence._path(store).read_bytes(),before)

    def test_old_endpoint_cannot_bridge_an_observed_reset_then_restore(self):
        self.sheet()
        row = self.w.rows[1]
        for stage,score in ((9,850000),(1,970000),(9,970000)):
            self.w.now += 100
            row.update(stage_cnt=stage,high_score=score,clear_cnt=1,full_combo_cnt=0,
                       update_datetime=iso(self.w.now-20))
            self.w.publish(self.w.now-5)
        self.sheet()
        self.assertEqual(self.sql("SELECT count(*) FROM practice_target WHERE status='completed' "
                                 "AND json_extract(spec,'$.chart')='song:2:course:4' "
                                 "AND json_extract(spec,'$.predicate.module')='pb'"),[(0,)])
        observation = json.loads(self.sql("SELECT observation FROM practice_observation WHERE chart='song:2:course:4'")[0][0])
        self.assertGreater(observation['counterResetSequence'],0)
        # A real new improvement after the reset is still provable normally.
        self.w.now += 100
        row.update(stage_cnt=10,high_score=980000,update_datetime=iso(self.w.now-20))
        self.w.publish(self.w.now-5)
        self.sheet()
        self.assertEqual(self.sql("SELECT count(*) FROM practice_target WHERE status='completed' "
                                 "AND json_extract(spec,'$.chart')='song:2:course:4' "
                                 "AND json_extract(spec,'$.predicate.module')='pb'"),[(1,)])
