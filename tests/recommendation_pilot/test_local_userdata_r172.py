"""Synthetic local-only fixtures: no real account or production reads."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from taiko_store import PublicationStore
from scripts.recommendation_pilot.local_userdata_r172 import (
    discover_userdata, iter_snapshots, read_selected)


def payload(uid='101', score=800000):
    return dict(profile=dict(userid=uid), songs=[
        dict(song_no=1, level=4, high_score=score, full_combo_cnt=1)])


def tree_state(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


class LocalUserdataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'userdata'
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def legacy(self, name, value):
        path = self.root / (name + 'data.json')
        # Publication projections can be hardlinks; model an atomic legacy
        # replacement without modifying its immutable managed object in place.
        path.unlink(missing_ok=True)
        path.write_text(json.dumps(value, sort_keys=True))
        return path

    def managed(self, uid='101', value=None):
        store = PublicationStore(self.root, uid)
        with store.exclusive():
            store.commit({'current': json.dumps(value or payload(uid), sort_keys=True).encode()})
        return store

    def test_legacy_current_only_no_history_and_no_mutation(self):
        self.legacy('101', payload())
        history = self.root / '101'
        history.mkdir()
        (history / 'data_broken.json').write_text('not a snapshot')
        before = tree_state(self.root)
        selection = discover_userdata(self.root)
        items = list(iter_snapshots(selection))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0][1]['songs'][0]['high_score'], 800000)
        self.assertEqual(tree_state(self.root), before)
        self.assertEqual(selection.summary['historiesRead'], 0)

    def test_managed_preferred_over_projection_and_alias(self):
        store = self.managed(value=payload(score=900000))
        self.legacy('101', payload(score=500000))
        self.legacy('nickname', payload(score=400000))
        before = tree_state(self.root)
        # Reader must not invoke the constructor which can create directories.
        with patch.object(PublicationStore, '__init__', side_effect=AssertionError('constructor called')):
            selected = discover_userdata(self.root)
            current, meta = read_selected(selected.account('101'))
        self.assertEqual(current['songs'][0]['high_score'], 900000)
        self.assertIn('publication', meta)
        self.assertEqual(selected.summary['counts']['selectedAccounts'], 1)
        self.assertEqual(selected.summary['counts']['managedProjectionNotRecounted'], 1)
        self.assertEqual(tree_state(self.root), before)
        self.assertTrue(store.base.exists())

    def test_pending_managed_never_falls_back_to_legacy_or_alias(self):
        store = self.managed()
        self.legacy('nickname', payload())
        (store.base / 'pending.json').write_text('{}')
        before = tree_state(self.root)
        selected = discover_userdata(self.root)
        self.assertEqual(selected.descriptors, ())
        self.assertGreaterEqual(selected.summary['counts']['sourceExcluded_ValueError'], 1)
        self.assertEqual(tree_state(self.root), before)

    def test_missing_store_directories_or_lock_never_recreated(self):
        for member in ('objects', 'commits', 'lock', 'committed.json'):
            with self.subTest(member=member):
                temp = tempfile.TemporaryDirectory()
                root = Path(temp.name) / 'userdata'
                root.mkdir()
                base = root / '.taiko-publications' / '101'
                base.mkdir(parents=True)
                for directory in ('objects', 'commits'):
                    if directory != member:
                        (base / directory).mkdir()
                for filename in ('lock', 'committed.json'):
                    if filename != member:
                        (base / filename).write_text('{}')
                if member == 'committed.json':
                    # A missing manifest with prior commit evidence differs
                    # from a constructor-created, never initialized store.
                    (base / 'commits' / 'orphan.json').write_text('{}')
                (root / '101data.json').write_text(json.dumps(payload()))
                before = tree_state(root)
                self.assertEqual(discover_userdata(root).descriptors, ())
                self.assertFalse((base / member).exists())
                self.assertEqual(tree_state(root), before)
                temp.cleanup()

    def test_empty_constructor_store_preserves_valid_legacy_current(self):
        store = PublicationStore(self.root, '101')
        self.legacy('101', payload())
        self.assertFalse((store.base / 'lock').exists())
        before = tree_state(self.root)
        selected = discover_userdata(self.root)
        self.assertEqual(len(selected.descriptors), 1)
        self.assertEqual(selected.descriptors[0].kind, 'legacy_current')
        self.assertEqual(read_selected(selected.descriptors[0])[0], payload())
        self.assertEqual(selected.summary['counts']['uninitializedPublicationDirectories'], 1)
        self.assertEqual(tree_state(self.root), before)
        self.assertFalse((store.base / 'lock').exists())

    def test_partial_empty_constructor_store_does_not_require_creation(self):
        base = self.root / '.taiko-publications' / '101'
        base.mkdir(parents=True)
        (base / 'lock').touch()
        self.legacy('101', payload())
        selected = discover_userdata(self.root)
        self.assertEqual(len(selected.descriptors), 1)
        self.assertFalse((base / 'objects').exists())
        self.assertFalse((base / 'commits').exists())

    def test_orphan_objects_block_legacy_without_manifest(self):
        store = PublicationStore(self.root, '101')
        (store.objects / 'orphan').write_bytes(b'old score')
        self.legacy('101', payload())
        self.legacy('nickname', payload())
        self.assertEqual(discover_userdata(self.root).descriptors, ())

    def test_publication_adoption_between_passes_rejects_legacy_descriptor(self):
        self.legacy('101', payload())
        selection = discover_userdata(self.root)
        self.managed()
        with self.assertRaisesRegex(ValueError, 'cannot fall back'):
            read_selected(selection.account('101'))

    def test_publication_intent_during_legacy_capture_is_rejected(self):
        from scripts.recommendation_pilot import local_userdata_r172 as reader
        self.legacy('101', payload())
        original = reader._legacy_capture

        def interrupted(root, path):
            result = original(root, path)
            store = PublicationStore(root, '101')
            (store.base / 'pending.json').write_text('{}')
            return result

        with patch.object(reader, '_legacy_capture', interrupted):
            self.assertEqual(discover_userdata(self.root).descriptors, ())

    def test_numeric_identity_mismatch_missing_identity_and_delta_excluded(self):
        self.legacy('101', payload(uid='202'))
        self.legacy('anonymous', dict(songs=[]))
        self.legacy('delta', dict(payload(), _meta=dict(full=False)))
        selected = discover_userdata(self.root)
        self.assertEqual(selected.descriptors, ())
        self.assertEqual(selected.summary['counts']['sourceExcluded_ValueError'], 3)

    def test_aliases_deduplicated_canonical_wins_and_equal_conflicts_isolated(self):
        self.legacy('101', payload())
        self.legacy('alias', payload(score=900000))
        self.legacy('other_a', payload('202', 100000))
        self.legacy('other_b', payload('202', 200000))
        selected = discover_userdata(self.root)
        self.assertEqual(len(selected.descriptors), 1)
        self.assertEqual(read_selected(selected.account('101'))[0]['songs'][0]['high_score'], 800000)
        self.assertEqual(selected.summary['counts']['conflictingAccountExcluded'], 1)

    def test_equal_alias_bytes_count_once(self):
        self.legacy('first_alias', payload())
        self.legacy('second_alias', payload())
        selected = discover_userdata(self.root)
        self.assertEqual(len(selected.descriptors), 1)
        self.assertEqual(selected.summary['counts']['aliasOrSecondarySourceNotRecounted'], 1)

    def test_changed_payload_is_excluded_on_second_pass(self):
        path = self.legacy('101', payload())
        selected = discover_userdata(self.root)
        path.write_text(json.dumps(payload(score=900000)))
        self.assertEqual(list(iter_snapshots(selected)), [])
        self.assertEqual(selected.summary['counts']['secondPassExcluded_ValueError'], 1)

    def test_new_publication_same_bytes_rejected_as_changed_anchor(self):
        store = self.managed()
        selected = discover_userdata(self.root)
        with store.exclusive():
            store.commit({'current': json.dumps(payload(), sort_keys=True).encode()})
        with self.assertRaisesRegex(ValueError, 'changed after discovery'):
            read_selected(selected.account('101'))

    def test_symlink_current_and_ancestor_and_store_escape_rejected(self):
        target = Path(self.temp.name) / 'external.json'
        target.write_text(json.dumps(payload()))
        (self.root / '101data.json').symlink_to(target)
        self.assertEqual(discover_userdata(self.root).descriptors, ())
        alias = Path(self.temp.name) / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            discover_userdata(alias)
        managed = self.root / '.taiko-publications'
        managed.mkdir()
        (managed / '101').symlink_to(self.root, target_is_directory=True)
        self.assertEqual(discover_userdata(self.root).descriptors, ())

    def test_summary_has_no_account_identifiers_paths_or_pb(self):
        self.legacy('101', payload())
        selected = discover_userdata(self.root)
        text = json.dumps(selected.summary)
        self.assertNotIn('"101"', text)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn('800000', text)
        self.assertNotIn('userid', repr(selected.descriptors))
        self.assertEqual(len(selected.summary['sourceMtimeRangeUnixSeconds']), 2)

    def test_legacy_and_managed_use_same_catalog_alias_normalization(self):
        songs = self.root.parent / 'songs'
        songs.mkdir()
        (songs / 'song_data.json').write_text(json.dumps([dict(id=2, legacy_ids=[1])]))
        self.legacy('101', payload())
        self.managed('202', payload('202'))
        selected = discover_userdata(self.root)
        values = list(iter_snapshots(selected))
        self.assertEqual(len(values), 2)
        self.assertTrue(all(item[1]['songs'][0]['song_no'] == 2 for item in values))


if __name__ == '__main__':
    unittest.main()
