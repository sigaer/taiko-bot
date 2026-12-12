"""Offline full-catalog recovery, strict read-through and reversible configuration."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.recommendation_pilot import rebuild_rhythm as recovery
from taiko_bot.portfolio import catalog_material as material
from taiko_bot.portfolio.catalog_structure import OFFICIAL, build, encode
from taiko_bot.portfolio.inputs import read, revision
from taiko_bot.portfolio.public_materials import PublicMaterials
from test_catalog_material import RAW


class RhythmRecovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.songs = self.root / 'songs'
        self.songs.mkdir()
        self.chart = self.root / '1.tja'
        self.chart.write_bytes(RAW)
        catalog = [dict(id=1, song_name='Test', shelf_status=0, level_4=8,
                        max_combo=[0, 0, 0, 192], tja_path='1.tja')]
        for name in ('song_data.json', 'song_data_raw.json'):
            (self.songs / name).write_bytes(encode(catalog))
        for name in ('rating_structured_with_ids.json', 'taiko_goku_onis.json', 'constants_id_v2.csv'):
            (self.songs / name).write_text('{}')
        self.primary = self.root / 'catalog-material.jsonl.gz'
        build(material.charts_for(catalog, catalog), self.root, self.primary, revision(self.songs),
              dict(complete=True, source=OFFICIAL))
        seed = self.root / 'old.gz'
        header, body = gzip.decompress(self.primary.read_bytes()).split(b'\n', 1)
        seed.write_bytes(gzip.compress(encode(dict(json.loads(header), algorithm='previous')) + b'\n' + body))
        self.config = self.root / 'inputs/catalog.json'
        self.config.parent.mkdir()
        self.config.write_bytes(encode(dict(structureIndex=str(seed), rhythm='unused', keep=True)))
        self.output = self.root / 'candidate'

    def stage(self):
        recovery.rebuild(self.root, self.songs, self.root, self.root, self.output)
        return read(self.output / 'catalog.json')

    def load(self, config):
        return material.load_material(self.root, self.songs, config)[2]

    def test_full_read_and_rollback_without_modifying_originals(self):
        originals = {p: p.read_bytes() for p in (self.primary, self.config, self.root / 'old.gz', self.chart)}
        self.assertFalse(self.load(read(self.config)))
        config = self.stage()
        self.assertTrue(config['keep'])
        row = self.load(config)['song:1:course:4']
        self.assertTrue(row['eligibleForProfile'])
        self.assertEqual((row['maxBPM'], row['noteCount']), (120, 192))
        self.assertEqual(set(row['features']), set(recovery.RHYTHM_FEATURES))
        self.assertNotIn('events', row)
        self.assertNotIn('colorSequence', row)
        self.assertFalse(self.load(read(self.output / 'previous-catalog.json')))
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        with self.assertRaises(FileExistsError):
            self.stage()
        self.primary.unlink()
        self.assertEqual(self.load(config)['song:1:course:4'], row)

    def test_unchanged_seed_reuses_validation_but_damaged_footer_is_rejected(self):
        config = self.stage()
        seed = Path(config['structureIndex'])
        plain = gzip.decompress(seed.read_bytes())
        seed.write_bytes(gzip.compress(plain, mtime=1))
        with PublicMaterials().activate(), patch.object(material, 'read_index', wraps=material.read_index) as read_index:
            self.assertTrue(self.load(config))
            self.assertEqual(read_index.call_count, 1)
            seed.write_bytes(gzip.compress(plain.rsplit(b'\n', 2)[0] + b'\n'))
            self.assertFalse(self.load(config))
            self.assertEqual(read_index.call_count, 2)
            self.assertEqual(len(material.read_complete(self.primary)[1]), 1)

    def test_algorithm_source_and_projection_drift_abort_without_publishing(self):
        with patch.object(recovery, 'algorithm_revision', return_value='different'), self.assertRaises(ValueError):
            self.stage()
        self.chart.write_bytes(RAW + b'\n')
        with self.assertRaisesRegex(ValueError, 'stale chart source'):
            self.stage()
        self.chart.write_bytes(RAW)
        with patch.object(recovery, 'charts_for', return_value=[]), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.output.exists())

    def test_later_maintenance_requires_matching_semantics_not_just_source_hash(self):
        config = self.stage()
        charts = read(self.songs / 'song_data.json')
        official = dict(complete=True, source=OFFICIAL)
        with PublicMaterials().activate():
            self.assertTrue(self.load(config))
            build(material.charts_for(charts, charts), self.root, self.primary, 'later', official)
            self.assertTrue(self.load(config))
            charts[0]['level_4'] = 7
            build(material.charts_for(charts, charts), self.root, self.primary, 'other', official)
            self.assertFalse(self.load(config))

    def test_no_profile_evidence_cannot_publish_a_bundle(self):
        with patch.object(recovery, 'extract', return_value=dict(
                canonicalChartId='song:1:course:4', sourceHash=sha256(RAW).hexdigest(),
                extractionStatus='unsupported_format', status='unknown')), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.output.exists())

    def test_mid_build_replacement_cannot_publish_stale_bundle(self):
        with patch.object(recovery, 'revision', side_effect=['old', 'new']), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.output.exists())

    def test_partial_is_not_profile_evidence(self):
        row = dict(id='song:1:course:4', notes=193, stars=8, sourceHash=sha256(RAW).hexdigest())
        result = recovery.compact(row, RAW)
        self.assertEqual(result['extractionStatus'], 'partial')
        self.assertFalse(result['eligibleForProfile'])

    def test_content_addressed_fallback_is_bound_to_mapping(self):
        digest = sha256(RAW).hexdigest()
        relative = Path('a' * 32) / (digest + '.tja')
        path = self.root / relative
        path.parent.mkdir()
        path.write_bytes(RAW)
        row = dict(path=str(relative), sourceHash=digest)
        self.assertEqual(recovery.mapped_bytes(row, self.songs, self.root), RAW)
        with self.assertRaises(ValueError):
            recovery.mapped_bytes(dict(row, path='../1.tja'), self.songs, self.root)
