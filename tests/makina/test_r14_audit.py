"""Audit disclosure, timestamp and read-only safety; synthetic objects only."""
from contextlib import contextmanager
from datetime import datetime
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/makina'))
from r14.common import ZONE, SUPPRESSED, distribution, partition, binary, ro_sqlite, receipt_readonly
from r14.activity import inspect
from simulate_r14_population import model


class DisclosureTests(unittest.TestCase):
    def test_release_gate_suppresses_rare_tails_and_nested_thresholds(self):
        from r14.disclosure import clean_distributions, finalize
        import json
        d=dict(n=100,mean=1.03,P10=1,P25=1,P50=1,P75=1,P90=1)
        self.assertEqual(clean_distributions(d,100)['status'],SUPPRESSED)
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as tmp:
            folder=Path(tmp)
            milestones={str(t):dict(metric='fc',threshold=t,counts=dict(yes=n,no_or_unconfirmed=100-n))
                        for t,n in ((1,80),(10,77),(50,40))}
            pop=dict(verified_readable_native=100,sources={'wahlap':97,'other':SUPPRESSED},
                     legacy_thresholds=milestones)
            (folder/'r1.4-population.json').write_text(json.dumps(pop))
            (folder/'r1.4-achievements.json').write_text('{}')
            finalize(folder)
            saved=json.loads((folder/'r1.4-population.json').read_text())
            self.assertEqual(saved['legacy_thresholds']['1']['counts']['yes'],SUPPRESSED)
            self.assertEqual(saved['legacy_thresholds']['10']['counts']['yes'],SUPPRESSED)
            self.assertEqual(saved['legacy_thresholds']['50']['counts']['yes'],40)
            first=(folder/'r1.4-population.json').read_bytes()
            finalize(folder)
            self.assertEqual(first,(folder/'r1.4-population.json').read_bytes())

    def test_small_and_complementary_cells(self):
        self.assertEqual(partition({'small':3,'large':97}),{'small':SUPPRESSED,'large':SUPPRESSED})
        self.assertEqual(binary(3,100),{'yes':SUPPRESSED,'no_or_unconfirmed':SUPPRESSED})
        self.assertEqual(distribution([0]*97+[1]*3)['status'],SUPPRESSED)
        self.assertEqual(distribution([1]*97+[20]*3)['status'],SUPPRESSED)
        self.assertEqual(distribution(range(10,30),population=25)['n'],SUPPRESSED)
        self.assertEqual(distribution(range(10,30))['P50'],19.5)

    def test_readonly_sqlite_denies_writes(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as tmp:
            path=Path(tmp)/'fixture.db'
            with sqlite3.connect(path) as c:
                c.execute('CREATE TABLE thing(value INTEGER)')
            c=ro_sqlite(path)
            self.assertEqual(c.execute('PRAGMA query_only').fetchone()[0],1)
            with self.assertRaises(sqlite3.OperationalError):
                c.execute('INSERT INTO thing VALUES(1)')
            c.close()

    def test_receipt_adapter_never_creates_or_fabricates(self):
        from taiko_bot.makina import display_receipts
        from taiko_bot.portfolio.batch import BatchStore
        original=display_receipts.save_displays
        with patch.object(display_receipts,'save_displays',side_effect=AssertionError('write')):
            with receipt_readonly():
                self.assertIsNone(display_receipts.save_displays('/not-created','synthetic',{},[]))
                with self.assertRaises(PermissionError):
                    with BatchStore('/not-created','synthetic')._transaction(create=True):
                        pass
        self.assertIs(display_receipts.save_displays,original)

    def test_hiroba_and_sync_clocks_never_become_play_dates(self):
        class Grant:
            source='hiroba'
            current={'songs':[{'song_no':1,'level':4}]}
            eligible={'song:1:course:4'}
        item=dict(record={'stage_cnt':1},lastPlayAt='2026-12-01 12:00:00',syncedAt='2026-12-01 13:00:00')
        with patch('taiko_bot.makina.evidence.capture_many',return_value={'song:1:course:4':item}),\
             patch('taiko_bot.makina.evidence._complete_counters',return_value=True):
            out=inspect(Grant(),datetime(2026,12,2,tzinfo=ZONE),{1})
            self.assertEqual(out['dated'],0)
            Grant.source='wahlap'; item['lastPlayAt']=None
            out=inspect(Grant(),datetime(2026,12,2,tzinfo=ZONE),{1})
            self.assertEqual(out['dated'],0)
            item['lastPlayAt']='2026-12-01 12:00:00'
            out=inspect(Grant(),datetime(2026,12,2,tzinfo=ZONE),{1})
            self.assertEqual(out['windows'][28]['days'],1)
            item['lastPlayAt']='2026-12-03 12:00:00'
            self.assertEqual(inspect(Grant(),datetime(2026,12,2,tzinfo=ZONE),{1})['dated'],0)

    def test_shop_single_source_and_economic_boundaries(self):
        from r14.common import config_snapshot
        config=config_snapshot(ROOT)
        self.assertEqual(len(config['shop']),9)
        self.assertEqual(sum(t['price'] for t in config['shop']),2180)
        result=model(config,[])
        self.assertEqual(result['analytical']['level_exp']['30'],8410)
        self.assertEqual(result['analytical']['whole_shop_by_tier']['5'],28)
        self.assertEqual(result['analytical']['52_week_max_after_whole_shop'],1980)

if __name__=='__main__':
    unittest.main()
