"""Real synthetic Publication receipts and native leases, without QQ simulation."""
from copy import deepcopy
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from taiko_bot.makina.legacy_history import recover
from taiko_bot.makina.legacy_snapshot import snapshot
from taiko_bot.makina.ledger import publication
from taiko_bot.makina.native import NativeReadError
from test_native import NativeFixture


class LegacyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(self.temp.cleanup)
        self.fx = NativeFixture(self.temp.name)
        self.current = dict(_meta=dict(source='wahlap', source_account=self.fx.player, merge_topology=[]),
                            songs=[dict(song_no=1, level=4, high_score=900000, full_combo_cnt=1)])
        self.fx.publish(self.current)
        with self.fx.reader.grant(self.fx.actor) as grant:
            self.first = json.loads(json.dumps(publication(grant)))
            self.baseline = snapshot(grant)

    def test_current_and_exact_first_are_independent_aggregates(self):
        self.current['songs'].append(dict(song_no=2, level=5, high_score=900000, dondaful_combo_cnt=1))
        self.fx.publish(self.current)
        with self.fx.reader.grant(self.fx.actor) as grant:
            latest = snapshot(grant)
            recovered = recover(grant, self.first)
        self.assertEqual(latest['metrics']['charts'], 2)
        self.assertEqual(recovered, self.baseline)
        self.assertNotIn('songs', recovered)
        self.assertTrue(recovered['authoritative'])
        with self.assertRaises(PermissionError):
            snapshot(grant)

    def test_same_publication_can_recover_without_ancestry(self):
        with self.fx.reader.grant(self.fx.actor) as grant:
            self.assertEqual(recover(grant, self.first), self.baseline)

    def test_missing_receipt_broken_chain_or_collected_object_falls_back(self):
        for kind in ('receipt', 'chain', 'object'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as directory:
                fx = NativeFixture(directory)
                fx.publish(self.current)
                with fx.reader.grant(fx.actor) as grant:
                    first = publication(grant)
                    old = deepcopy(grant._view.manifest)
                fx.publish(dict(self.current, middle=True))
                middle = deepcopy(fx.publication)
                fx.publish(dict(self.current, later=True))
                base = fx.userdata / '.taiko-publications' / fx.player
                target = (base / 'objects' / old['files']['current']['sha256'] if kind == 'object'
                          else base / 'commits' / ((middle if kind == 'chain' else old)['commitId'] + '.json'))
                target.unlink()
                with fx.reader.grant(fx.actor) as grant:
                    self.assertIsNone(recover(grant, first))

    def test_first_anchor_must_match_all_saved_identity_fields(self):
        self.fx.publish(dict(self.current, second=True))
        with self.fx.reader.grant(self.fx.actor) as grant:
            for key, value in [('fingerprint', '0' * 64), ('catalog', 'changed'), ('source', 'hiroba'),
                               ('id', '0' * 32), ('sequence', True), ('lineage', ['wahlap', 'other', []])]:
                with self.subTest(key=key):
                    self.assertIsNone(recover(grant, dict(self.first, **{key: value})))

    def test_catalog_or_alias_change_forces_adoption(self):
        path = self.fx.songs / 'song_data.json'
        rows = json.loads(path.read_text())
        rows[0]['legacy_ids'] = [99]
        path.write_text(json.dumps(rows))
        with self.fx.reader.grant(self.fx.actor) as grant:
            self.assertIsNone(recover(grant, self.first))

    def test_duplicate_old_rows_cannot_be_recovered_as_clean_history(self):
        self.current['songs'].append(dict(self.current['songs'][0]))
        self.fx.publish(self.current)
        with self.fx.reader.grant(self.fx.actor) as grant:
            first = publication(grant)
            self.assertIsNone(recover(grant, first))
            self.assertIsNone(snapshot(grant)['metrics']['charts'])

    def test_missing_source_account_cannot_certify_historical_ownership(self):
        del self.current['_meta']['source_account']
        self.fx.publish(self.current)
        with self.fx.reader.grant(self.fx.actor) as grant:
            first = publication(grant)
            self.assertIsNone(recover(grant, first))
            self.assertFalse(snapshot(grant)['authoritative'])
            self.assertTrue(all(value is None for value in snapshot(grant)['metrics'].values()))

    def test_merged_or_foreign_current_fails_before_collection(self):
        for field, value in [('source_account', 'other'), ('merge_topology', ['other'])]:
            current = deepcopy(self.current)
            current['_meta'][field] = value
            self.fx.publish(current)
            with self.assertRaises(NativeReadError), self.fx.reader.grant(self.fx.actor):
                self.fail('Invalid lineage reached Legacy')

    def test_source_switch_preserves_old_anchor_but_cannot_recover_it(self):
        self.current['_meta']['source'] = 'hiroba'
        self.current['songs'][0]['_hiroba_crown'] = 'gold'
        self.fx.state.records = [(1, self.fx.actor, self.fx.player, 1, 1, 'hiroba', 0)]
        self.fx.publish(self.current)
        with self.fx.reader.grant(self.fx.actor) as grant:
            self.assertIsNone(recover(grant, self.first))

    def test_bound_and_final_authorization_check_are_enforced(self):
        self.fx.publish(dict(self.current, second=True))
        with self.fx.reader.grant(self.fx.actor) as grant:
            with patch('taiko_bot.makina.legacy_history.MAX_PUBLICATIONS', 0):
                self.assertIsNone(recover(grant, self.first))
            with patch('taiko_bot.makina.legacy_history.monotonic', side_effect=[0, 6]):
                self.assertIsNone(recover(grant, self.first))
        with self.assertRaises(NativeReadError), self.fx.reader.grant(self.fx.actor) as grant:
            def revoke(*args):
                self.fx.state.records = []
                return None
            with patch('taiko_bot.makina.legacy_history.from_view', side_effect=revoke):
                recover(grant, self.first)
