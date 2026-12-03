import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import catalog_material as material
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

    def load(self, **kwargs):
        return material.load_material(self.root, self.songs, self.config,
                                      tja_root=self.root, asset_root=self.root, **kwargs)

    def test_reports_each_validation_failure_separately(self):
        header, _ = read_index(self.seed)
        for field, value, code in [('catalogRevision', 'new', 'catalog_revision_mismatch'),
                                   ('algorithm', 'new', 'algorithm_revision_mismatch'),
                                   ('official', dict(complete=False, source=OFFICIAL), 'official_catalog_incomplete')]:
            self.assertEqual(material.validation_errors(dict(header, **{field: value}),
                             header['catalogRevision'], header['algorithm']), [code])

    def test_isplayed_change_reuses_structure_and_preserves_reviewed_inputs(self):
        self.catalog[0]['isPlayed'] = True
        self.publish()
        with patch('taiko_bot.portfolio.catalog_structure.measure', side_effect=AssertionError('must reuse')):
            header, rows, rhythm = self.load()
        self.assertEqual(header['catalogRevision'], revision(self.songs))
        self.assertEqual(rhythm['song:1:course:4']['marker'], 'reviewed')
        self.assertIn('timing', rows['song:1:course:4'])
        self.assertEqual(self.seed.read_bytes(), self.original_seed)
        with patch.object(material, 'build', side_effect=AssertionError('warm cache')):
            self.assertEqual(self.load(refresh=False), (header, rows, rhythm))

    def test_added_removed_and_changed_charts_refresh_without_stale_rhythm(self):
        self.catalog[0]['level_4'] = 7
        (self.root / '1.tja').write_bytes(RAW.replace(b'LEVEL:8', b'LEVEL:7'))
        self.catalog.append(dict(self.catalog[0], id=2, tja_path='2.tja', level_4=8))
        (self.root / '2.tja').write_bytes(RAW)
        self.publish()
        _, rows, rhythm = self.load()
        self.assertEqual(set(rows), {'song:1:course:4', 'song:2:course:4'})
        self.assertEqual(rows['song:1:course:4']['stars'], 7)
        self.assertEqual(rhythm, {})
        self.catalog[0]['shelf_status'] = 1
        self.publish()
        _, rows, _ = self.load()
        self.assertEqual(set(rows), {'song:2:course:4'})

    def test_algorithm_change_rebuilds_and_withdraws_old_rhythm(self):
        from taiko_bot.portfolio.catalog_structure import measure
        with patch.object(material, 'algorithm_revision', return_value='new'), \
             patch('taiko_bot.portfolio.catalog_structure.algorithm_revision', return_value='new'), \
             patch('taiko_bot.portfolio.catalog_structure.measure', wraps=measure) as measured:
            header, _, rhythm = self.load()
        self.assertEqual(header['algorithm'], 'new')
        self.assertEqual(measured.call_count, 1)
        self.assertEqual(rhythm, {})

    def test_incomplete_authority_is_not_silently_bypassed(self):
        build(material.charts_for(self.catalog, self.catalog), self.root, self.seed,
              revision(self.songs), dict(complete=False, source=OFFICIAL))
        with self.assertRaisesRegex(ValueError, 'official_catalog_incomplete'):
            self.load()

    def test_racing_refresh_keeps_last_good_cache(self):
        self.catalog[0]['isPlayed'] = True
        self.publish()
        self.load()
        cache = self.root / 'catalog-material.jsonl.gz'
        before = cache.read_bytes()
        self.catalog[0]['isPlayed'] = False
        self.publish()

        def racing_build(*args, **kwargs):
            result = build(*args, **kwargs)
            self.catalog[0]['song_name'] = 'Changed while building'
            self.publish()
            return result

        with patch.object(material, 'build', side_effect=racing_build), \
             self.assertRaisesRegex(ValueError, 'catalog_advanced_during_refresh'):
            self.load()
        self.assertEqual(cache.read_bytes(), before)
        self.assertEqual(self.seed.read_bytes(), self.original_seed)
        self.assertFalse(list(self.root.glob('.catalog-material-*')))

    def test_corrupt_cache_recovers_and_preflight_blocks_stale_material(self):
        self.catalog[0]['isPlayed'] = True
        self.publish()
        with self.assertRaisesRegex(ValueError, 'catalog_revision_mismatch'):
            self.load(refresh=False)
        (self.root / 'catalog-material.jsonl.gz').write_bytes(b'broken gzip')
        self.assertEqual(self.load()[0]['catalogRevision'], revision(self.songs))

    def test_unbound_rhythm_does_not_publish_new_cache(self):
        self.catalog[0]['isPlayed'] = True
        self.publish()
        self.rhythm.write_text(json.dumps(dict(catalogRevision='wrong', charts={})))
        with self.assertRaisesRegex(ValueError, 'rhythm_seed_revision_mismatch'):
            self.load()
        self.assertFalse((self.root / 'catalog-material.jsonl.gz').exists())
