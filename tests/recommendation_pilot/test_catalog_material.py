"""Last-good serving is independent of catalog freshness and maintenance failures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import catalog_material as material
from taiko_bot.portfolio import catalog_maintenance as maintenance
from taiko_bot.portfolio.catalog_projection import current_structures
from taiko_bot.portfolio.catalog_structure import OFFICIAL, build, read_index
from taiko_bot.portfolio.inputs import revision

RAW = b'TITLE:Test\nBPM:120\nOFFSET:0\nCOURSE:Oni\nLEVEL:8\n#START\n' + b'11111111,\n' * 24 + b'#END\n'


class CatalogMaterialTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.songs = self.root / 'songs'
        self.songs.mkdir()
        self.catalog = [dict(id=1, song_name='Test', shelf_status=0, level_4=8,
                             max_combo=[0, 0, 0, 192], tja_path='1.tja')]
        self.publish()
        for name in ('rating_structured_with_ids.json', 'taiko_goku_onis.json', 'constants_id_v2.csv'):
            (self.songs / name).write_text('{}')
        (self.root / '1.tja').write_bytes(RAW)
        self.seed = self.root / 'seed.gz'
        build(material.charts_for(self.catalog, self.catalog), self.root, self.seed,
              revision(self.songs), dict(complete=True, source=OFFICIAL))
        header, rows = read_index(self.seed)
        self.rhythm = self.root / 'rhythm.json'
        self.rhythm.write_text(json.dumps(dict(catalogRevision=header['catalogRevision'], charts={
            cid: dict(sourceHash=row['sourceHash'], marker='reviewed') for cid, row in rows.items()})))
        self.config = dict(structureIndex=str(self.seed), rhythm=str(self.rhythm))
        self.original_seed = self.seed.read_bytes()

    def publish(self):
        for name in ('song_data.json', 'song_data_raw.json'):
            (self.songs / name).write_text(json.dumps(self.catalog))

    def load(self):
        return material.load_material(self.root, self.songs, self.config)

    def refresh(self):
        return maintenance.refresh_material(self.root, self.songs, self.config,
                                            tja_root=self.root, asset_root=self.root)

    def test_reads_never_check_catalog_hash_rebuild_or_wait_for_writer(self):
        before = self.load()
        self.catalog[0]['isPlayed'] = True
        self.catalog[0]['arcade_availability'] = {'observed_at': 'tomorrow'}
        self.publish()
        self.assertNotEqual(revision(self.songs), before[0]['catalogRevision'])
        with patch.object(maintenance, 'revision', side_effect=AssertionError('no freshness gate')), \
                patch.object(maintenance, 'build', side_effect=AssertionError('no request rebuild')), \
                patch('fcntl.flock', side_effect=AssertionError('no request lock')):
            self.assertEqual(self.load(), before)
        self.assertFalse((self.root / 'catalog-material.jsonl.gz').exists())

    def test_explicit_update_reuses_structure_and_preserves_reviewed_inputs(self):
        self.catalog[0]['isPlayed'] = True
        self.publish()
        with patch('taiko_bot.portfolio.catalog_structure.measure', side_effect=AssertionError('must reuse')):
            self.assertEqual(self.refresh()['status'], 'updated')
        header, rows, rhythm = self.load()
        self.assertEqual(header['catalogRevision'], revision(self.songs))
        self.assertIn('timing', rows['song:1:course:4'])
        self.assertEqual(rhythm['song:1:course:4']['marker'], 'reviewed')
        self.assertEqual(self.seed.read_bytes(), self.original_seed)

    def test_new_chart_and_failed_maintenance_do_not_remove_existing_candidates(self):
        before = self.load()
        self.catalog.append(dict(self.catalog[0], id=2, tja_path='2.tja'))
        self.publish()
        with patch.object(maintenance, 'build', side_effect=OSError('synthetic outage')):
            self.assertEqual(self.refresh()['status'], 'retained')
        self.assertEqual(self.load(), before)
        self.assertEqual(set(current_structures(self.load()[1], self.songs)), {'song:1:course:4'})
        (self.root / '2.tja').write_bytes(RAW)
        self.assertEqual(self.refresh()['status'], 'updated')
        self.assertEqual(set(current_structures(self.load()[1], self.songs)), {'song:1:course:4', 'song:2:course:4'})

    def test_changed_chart_is_withdrawn_individually_and_current_title_is_used(self):
        rows = self.load()[1]
        self.catalog[0]['song_name'] = 'New title'
        self.publish()
        self.assertEqual(current_structures(rows, self.songs)['song:1:course:4']['title'], 'New title')
        for field, value in [('level_4', 7), ('max_combo', [0, 0, 0, 200]), ('tja_path', 'replacement.tja'),
                             ('shelf_status', 1)]:
            with self.subTest(field=field):
                original = self.catalog[0][field]
                self.catalog[0][field] = value
                self.publish()
                self.assertEqual(current_structures(rows, self.songs), {})
                self.catalog[0][field] = original

    def test_algorithm_change_is_maintenance_work_not_request_outage(self):
        from taiko_bot.portfolio.catalog_structure import measure
        before = self.load()
        with patch('taiko_bot.portfolio.catalog_structure.algorithm_revision', return_value='new'), \
                patch('taiko_bot.portfolio.catalog_structure.measure', wraps=measure) as measured:
            self.assertEqual(self.load(), before)
            self.assertEqual(self.refresh()['status'], 'updated')
        self.assertEqual(measured.call_count, 1)
        with patch.object(material, 'read_complete', wraps=material.read_complete) as read:
            header, _, rhythm = self.load()
        read.assert_called_once_with(self.root / 'catalog-material.jsonl.gz')
        self.assertEqual(header['algorithm'], 'new')
        self.assertEqual(rhythm, {})

    def test_racing_update_keeps_the_last_complete_cache_available(self):
        self.refresh()
        cache = self.root / 'catalog-material.jsonl.gz'
        before = cache.read_bytes()
        expected = self.load()

        def racing_build(*args, **kwargs):
            self.assertEqual(self.load(), expected)  # reader works during a locked write
            result = build(*args, **kwargs)
            self.catalog[0]['song_name'] = 'Changed while building'
            self.publish()
            return result

        with patch.object(maintenance, 'build', side_effect=racing_build):
            self.assertEqual(self.refresh()['status'], 'retained')
        self.assertEqual(cache.read_bytes(), before)
        self.assertEqual(self.load(), expected)
        self.assertFalse(list(self.root.glob('.catalog-material-*')))

    def test_broken_cache_falls_back_without_rebuilding_during_query(self):
        before = self.load()
        (self.root / 'catalog-material.jsonl.gz').write_bytes(b'broken gzip')
        self.assertEqual(self.load(), before)
        self.assertEqual((self.root / 'catalog-material.jsonl.gz').read_bytes(), b'broken gzip')
        self.assertEqual(self.refresh()['status'], 'updated')

    def test_missing_seed_or_optional_rhythm_does_not_disable_valid_cache(self):
        self.refresh()
        self.seed.unlink()
        self.assertEqual(len(self.load()[1]), 1)
        self.assertEqual(self.load()[2], {})

    def test_matching_seed_header_does_not_bypass_body_validation(self):
        self.refresh()
        self.assertTrue(self.load()[2])
        self.seed.write_bytes(self.original_seed[:-12])
        self.assertEqual(self.load()[2], {})
        self.assertEqual(len(self.load()[1]), 1)

    def test_unbound_or_corrupt_optional_rhythm_only_withdraws_that_evidence(self):
        for value in ('broken', json.dumps(dict(catalogRevision='wrong', charts={}))):
            self.rhythm.write_text(value)
            self.assertEqual(self.refresh()['status'], 'updated')
            self.assertEqual(len(self.load()[1]), 1)
            self.assertEqual(self.load()[2], {})

    def test_all_chart_analysis_failures_cannot_replace_the_last_good_index(self):
        self.refresh()
        cache = self.root / 'catalog-material.jsonl.gz'
        before = cache.read_bytes()
        (self.root / '1.tja').unlink()
        self.assertEqual(self.refresh()['status'], 'retained')
        self.assertEqual(cache.read_bytes(), before)
        self.assertIn('timing', self.load()[1]['song:1:course:4'])

    def test_incomplete_authority_still_cannot_be_used_as_evidence(self):
        build(material.charts_for(self.catalog, self.catalog), self.root, self.seed,
              revision(self.songs), dict(complete=False, source=OFFICIAL))
        with self.assertRaisesRegex(ValueError, 'official_catalog_incomplete'):
            self.load()
