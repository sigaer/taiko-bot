"""Default continuous engine, transaction isolation and private DB boundaries."""
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest

from experience import World
from taiko_bot.makina.engine import GrowthEngine


class EngineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name)

    def execute(self, **options):
        with self.w.fx.reader.grant(self.w.fx.actor) as grant:
            return self.w.engine.execute(grant, now=self.w.now, validate=options.pop('validate', grant.verify), **options)

    def test_public_entry_is_the_only_continuous_engine(self):
        self.assertIsInstance(self.w.engine, GrowthEngine)
        self.execute()
        with sqlite3.connect(self.w.path) as conn:
            self.assertGreater(conn.execute('SELECT COUNT(*) FROM practice_target').fetchone()[0], 12)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM mission').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM plan_generation').fetchone()[0], 0)

    def test_private_database_and_symlink_rejection(self):
        self.execute()
        self.assertEqual(stat.S_IMODE(self.w.path.stat().st_mode), 0o600)
        link = self.w.path.with_name('unsafe.sqlite')
        link.symlink_to(self.w.path)
        self.w.engine = GrowthEngine(link)
        with self.assertRaises(ValueError):
            self.execute()

    def test_unknown_or_newer_schema_is_not_modified(self):
        for name, application, version in [('foreign', 12, 1), ('newer', 0x4D414B49, 99)]:
            path = self.w.fx.root / (name+'.sqlite')
            with sqlite3.connect(path) as conn:
                conn.execute(f'PRAGMA application_id={application}')
                conn.execute(f'PRAGMA user_version={version}')
            before = path.read_bytes()
            self.w.engine = GrowthEngine(path)
            with self.assertRaises(ValueError):
                self.execute()
            self.assertEqual(path.read_bytes(), before)

    def test_base_exception_rolls_back_evidence_rewards_and_cursor(self):
        self.execute()
        self.w.play()
        checks = []
        def validate():
            checks.append(1)
            if len(checks) == 2:
                raise SystemExit('synthetic termination')
        with self.assertRaises(SystemExit):
            self.execute(validate=validate)
        with sqlite3.connect(self.w.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM reward').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM practice_event').fetchone()[0], 0)
        self.assertGreater(self.execute()['settled'], 0)

    def test_restart_rebuilds_only_the_immutable_asset_ledger(self):
        self.execute()
        self.w.play()
        result = self.execute()
        self.w.engine = GrowthEngine(self.w.path)
        expected = {key: result['profile'][key] for key in ('exp', 'sand', 'bond')}
        self.assertEqual(self.w.engine.rebuild(self.w.fx.player), expected)
        with self.w.fx.reader.grant(self.w.fx.actor) as grant:
            self.assertEqual(self.w.engine.repair_profile(grant, validate=grant.verify), expected)
        self.assertEqual(self.execute()['settled'], 0)
