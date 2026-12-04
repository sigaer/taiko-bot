"""Legacy transaction, permanence and Journey isolation; no QQ simulation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.makina import achievements, collection, legacy, memories
from taiko_bot.makina.collection_catalog import ACHIEVEMENTS, BY_ID
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.ledger import Ledger, observe_player
from taiko_bot.makina.legacy_catalog import MILESTONES, TITLE_ROWS
from taiko_bot.makina.schema import APPLICATION_ID


def sample(grant, amount=600, coverage='lower_bound'):
    return dict(publication=grant.publication_id, sequence=grant.sequence, fingerprint=grant.fingerprint,
                source=grant.source, lineage=grant.lineage, catalog_revision=grant.catalog_revision,
                authoritative=True, metrics=dict.fromkeys(('charts','songs','clear','fc','df'), amount),
                coverage=dict.fromkeys(('charts','songs','clear','fc','df'), coverage), issues={}, courses={'4': amount})


class LegacyLedger(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, 'growth.sqlite')
        self.ledger = Ledger(self.path)
        self.grant = SimpleNamespace(player_id='p', publication_id='p1', sequence=1, fingerprint='f1',
                                     source='wahlap', lineage=('wahlap','p',()), catalog_revision='c1',
                                     previous_publication_id=None)
        self.latest = sample(self.grant)
        self.engine = GrowthEngine(self.path)
        self.addCleanup(patch.stopall)
        patch('taiko_bot.makina.legacy.snapshot', side_effect=lambda g: deepcopy(self.latest)).start()
        self.recover = patch('taiko_bot.makina.legacy.recover', return_value=None).start()

    def call(self, *, now=100, fail=False):
        with self.ledger.transaction() as c:
            new = not c.execute('SELECT 1 FROM player WHERE player=?', (self.grant.player_id,)).fetchone()
            observe_player(c, self.grant, now)
            result = legacy.reconcile(c, self.grant, now, new_player=new)
            if fail:
                raise PermissionError('revoked final grant')
            return result

    def advance(self, amount=1):
        self.grant.previous_publication_id = self.grant.publication_id
        self.grant.sequence += 1
        self.grant.publication_id = 'p' + str(self.grant.sequence)
        self.grant.fingerprint = 'f' + str(self.grant.sequence)
        self.latest = sample(self.grant, amount)

    def seed_old(self):
        with self.ledger.transaction() as c:
            observe_player(c, self.grant, 1)

    def rows(self, c, table):
        return [tuple(row) for row in c.execute(f'SELECT * FROM {table}')]

    def test_new_baseline_latest_distinct_and_permanent_after_restart(self):
        result = self.call()
        self.assertEqual(result['baseline_kind'], 'first_makina_observation')
        before = result['baseline']
        self.recover.assert_not_called()
        self.advance(2)
        result = self.call(now=200)
        self.assertEqual(result['baseline'], json.loads(json.dumps(before)))
        self.assertEqual(result['latest']['metrics']['charts'], 2)
        self.assertTrue(result['comparable'])
        self.assertEqual(result['new_milestones'], 0)
        with Ledger(self.path).transaction() as c:
            self.assertEqual(json.loads(c.execute('SELECT baseline FROM legacy_profile').fetchone()[0]), result['baseline'])
            self.assertEqual(len(collection.holdings(c, 'p')[0]), 5)
            for statement in ('UPDATE legacy_profile SET baseline=baseline',
                              'UPDATE legacy_profile SET baseline_at=0', 'DELETE FROM legacy_profile',
                              'UPDATE legacy_milestone SET metric_value=0', 'DELETE FROM legacy_milestone'):
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute(statement)

    def test_old_recovery_and_auto_adoption(self):
        self.seed_old()
        first = deepcopy(self.latest)
        self.advance(1)
        self.recover.return_value = first
        result = self.call()
        self.assertEqual(result['baseline_kind'], 'makina_first_publication')
        self.assertEqual(result['baseline']['metrics']['charts'], 600)
        self.assertEqual(result['latest']['metrics']['charts'], 1)
        self.assertGreater(result['new_milestones'], 10)
        # A different existing player whose first receipt is gone safely adopts.
        self.grant.player_id = 'q'
        self.grant.lineage = ('wahlap', 'q', ())
        self.latest = sample(self.grant, 1)
        self.seed_old()
        self.recover.return_value = None
        other = self.call()
        self.assertEqual(other['baseline_kind'], 'r1_3_adoption')
        self.assertLess(other['new_milestones'], result['new_milestones'])

    def test_duplicate_concurrent_opens_one_baseline_and_entitlement(self):
        with ThreadPoolExecutor(4) as workers:
            results = list(workers.map(lambda _: self.call(), range(8)))
        self.assertEqual(sum(r['adopted'] for r in results), 1)
        with self.ledger.transaction() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM legacy_profile').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM inventory_entitlement').fetchone()[0], 5)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM legacy_milestone').fetchone()[0],
                             sum(m.threshold <= 600 for m in MILESTONES))

    def test_unknown_and_untrusted_source_do_not_unlock(self):
        self.latest['metrics'] = dict.fromkeys(self.latest['metrics'])
        self.latest['coverage'] = dict.fromkeys(self.latest['coverage'], 'unavailable')
        self.assertEqual(self.call()['new_milestones'], 0)
        self.advance()
        self.latest['authoritative'] = False
        self.assertEqual(self.call()['new_milestones'], 0)
        self.advance()
        self.assertEqual(self.call()['new_milestones'], 3)  # CLEAR / FC / DF at 1

    def test_snapshot_change_marks_scope_without_overwriting_baseline(self):
        baseline = self.call()['baseline']
        self.grant.catalog_revision = 'new-catalog'
        self.latest = sample(self.grant)
        changed = self.call()
        self.assertFalse(changed['comparable'])
        self.assertEqual(changed['baseline'], json.loads(json.dumps(baseline)))
        self.assertEqual(changed['new_milestones'], 0)

    def test_last_authorization_failure_rolls_back_every_write_and_migration(self):
        with self.assertRaises(PermissionError):
            self.call(fail=True)
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0], 0)
        self.call()
        self.advance(1001)
        with self.assertRaises(PermissionError):
            self.call(fail=True)
        with self.ledger.transaction() as c:
            self.assertEqual(json.loads(c.execute('SELECT latest FROM legacy_profile').fetchone()[0])['sequence'], 1)
            self.assertFalse(c.execute("SELECT 1 FROM legacy_milestone WHERE milestone_id='legacy_charts_1000'").fetchone())

    def test_inventory_error_rolls_back_profile_and_milestones(self):
        self.seed_old()
        with self.ledger.transaction() as c:
            c.execute("CREATE TRIGGER fail_legacy BEFORE INSERT ON inventory_entitlement "
                      "BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call()
        with self.ledger.transaction() as c:
            self.assertFalse(c.execute('SELECT * FROM legacy_profile').fetchall())
            self.assertFalse(c.execute('SELECT * FROM legacy_milestone').fetchall())

    def test_journey_rows_counters_and_memories_unchanged(self):
        self.seed_old()
        with self.ledger.transaction() as c:
            c.execute("INSERT INTO cycle VALUES('p',1,2,3,'{}','{}','{}',0,NULL)")
            c.execute("INSERT INTO reward(player,week,kind,entitlement,exp,sand,bond,at,reason,reference,"
                      "rule_version,normalization_version) VALUES('p',1,'WeeklyTier','4',80,100,4,1,'','','','')")
            c.execute("UPDATE profile SET exp=80,sand=100,bond=4 WHERE player='p'")
            c.execute("INSERT INTO purchase VALUES(1,'p','first_explorer',60,'1.0',1,'purchase/1')")
            c.execute("INSERT INTO inventory_entitlement VALUES('p','first_explorer',1,'purchase/1')")
            c.execute("INSERT INTO growth_memory VALUES('p','purchase',1,'','first_explorer')")
            c.execute("INSERT INTO mission(player,week,spec,status,baseline) VALUES('p',1,'{}','accepted','immutable')")
            tables = ('profile','cycle','mission','reward','purchase','evidence_event','crown_milestone',
                      'achievement_unlock','growth_memory','activity')
            before = {table:self.rows(c,table) for table in tables}
            counts = achievements.progress(c,'p',self.engine.rules)[0]
        self.call()
        with self.ledger.transaction() as c:
            self.assertEqual(before, {table:self.rows(c,table) for table in tables})
            self.assertEqual(counts, achievements.progress(c,'p',self.engine.rules)[0])
            self.assertEqual(len(ACHIEVEMENTS),44)
            self.assertEqual(collection.available_sand(c,'p'),40)
            self.assertEqual(memories.reconcile(c,'p',counts,self.engine.rules), [])
            self.assertEqual(c.execute('PRAGMA application_id').fetchone()[0],APPLICATION_ID)
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],1)
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())

    def test_permanent_titles_equip_without_payment_and_single_existing_memory(self):
        self.call()
        with self.ledger.transaction() as c:
            for number,item,*_ in TITLE_ROWS:
                self.assertEqual(collection.act(c,'p','equip',number,200),'equipped')
                self.assertEqual(collection.holdings(c,'p')[1],item)
                self.assertTrue(BY_ID[item].description.startswith('履历里程碑'))
            self.assertTrue(memories.remember_equipped(c,'p',200))
            self.assertFalse(memories.remember_equipped(c,'p',300))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM growth_memory').fetchone()[0],1)
            self.assertEqual(collection.available_sand(c,'p'),0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM purchase').fetchone()[0],0)

    def test_engine_wires_legacy_into_final_authorization_fence(self):
        checks = []
        def validate():
            checks.append(True)
            if len(checks) == 2:
                raise PermissionError('account changed')
        with patch('taiko_bot.makina.weekly_engine.candidates.list_candidates',return_value=[]), \
             patch('taiko_bot.makina.weekly_engine.refresh'):
            with self.assertRaises(PermissionError):
                self.engine.execute(self.grant,now=100,validate=validate)
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0],0)


class NativeLegacyTransaction(unittest.TestCase):
    def test_real_native_lease_two_accounts_restart_and_same_publication(self):
        from test_native import NativeFixture
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        fixture = NativeFixture(temp.name)
        path = Path(temp.name,'growth.sqlite')
        def publish(amount):
            fixture.publish(dict(_meta=dict(source='wahlap',source_account=fixture.player),
                                 songs=[dict(song_no=i,level=4,stage_cnt=2,high_score=800000,
                                             full_combo_cnt=1) for i in range(1,amount+1)]))
        def execute():
            with fixture.reader.grant(fixture.actor) as grant, \
                 patch('taiko_bot.makina.weekly_engine.candidates.list_candidates',return_value=[]):
                return GrowthEngine(path).execute(grant,now=1796212800,validate=grant.verify)
        publish(12)
        first = execute()
        again = execute()
        self.assertEqual(first['legacy']['baseline'],again['legacy']['baseline'])
        self.assertEqual(first['legacy']['latest'],again['legacy']['latest'])
        self.assertEqual(first['legacy']['baseline_kind'],'first_makina_observation')
        self.assertEqual(again['legacy']['new_milestones'],0)
        self.assertEqual(first['legacy']['latest']['metrics']['fc'],12)
        self.assertEqual(first['profile']['exp'],0)
        self.assertEqual(first['profile']['bond'],0)
        self.assertEqual(first['available_sand'],0)
        self.assertEqual(first['new_memories'],[])
        fixture.player = '10002'
        fixture.state.records = [(2,fixture.actor,fixture.player,1,1,'wahlap',0)]
        publish(1)
        second = execute()
        self.assertEqual(second['legacy']['latest']['metrics']['charts'],1)
        with Ledger(path).transaction() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM legacy_profile').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM reward').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM growth_memory').fetchone()[0],0)


if __name__ == '__main__':
    unittest.main()
