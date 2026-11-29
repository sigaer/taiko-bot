"""Synthetic identity proofs; no production chart/player I/O."""
from copy import deepcopy
from types import SimpleNamespace
import hashlib
import unittest

from taiko_bot.recommendation_pilot.chart_mapping_r14 import (
    map_snapshot, source_revision, ledger_revision, score_identity)

RAW = b'TITLE:A\nBPM:120\nCOURSE:Edit\nLEVEL:9\n#START\n1234,\n#END\n'


def fixture():
    rule = dict(id=7, level=5, initial_points=1000, ok_points=500, tenjo_score=4000, max_combo=4)
    revision = source_revision(RAW, 5)
    item = SimpleNamespace(song_id=7, level=5, chart_identity=score_identity(revision, rule), chart_revision=revision)
    authority = dict(catalogRevision='a' * 64, charts={'7:5': dict(chartId='song:7:course:5',
        sourceSongId=7, difficulty=5, exists=True, officialStar=9,
        policies={'cn_current_playable': {'eligible': True}})})
    return SimpleNamespace(charts=(item,)), authority, [rule]


def mapped(sources=None, source_hashes=None):
    return map_snapshot(*fixture(), sources=sources, source_hashes=source_hashes)['charts']['7:5']


class ChartMappingTests(unittest.TestCase):
    def test_exact_source_and_scoring_bind_course_and_canonical(self):
        row = mapped({'7:5': RAW})
        self.assertEqual(row['identityStatus'], 'verified')
        self.assertEqual(row['revisionStatus'], 'verified')
        self.assertEqual(row['sourceHash'], hashlib.sha256(RAW).hexdigest())
        self.assertEqual(row['canonicalChartId'], 'song:7:course:5')
        self.assertEqual(row['revisionMethod'], 'producer-normalized-full-source')

    def test_translation_projection_is_exact_and_does_not_change_notes(self):
        raw = RAW + b'TITLEZH:Translation\nSUBTITLEZH_TW:Subtitle\n'
        row = mapped({'7:5': raw})
        self.assertEqual(row['identityStatus'], 'verified')
        self.assertEqual(row['transformedMetadata'], ['TITLEZH', 'SUBTITLEZH_TW'])
        self.assertEqual(row['sourceHash'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(mapped({'7:5': raw.replace(b'1234', b'1244')})['identityStatus'], 'unavailable')

    def test_offsets_and_titles_are_not_note_revision_or_audio_equivalence(self):
        self.assertEqual(source_revision(RAW, 5), source_revision(RAW + b'OFFSET:0.2\nTITLE:B\n', 5))
        self.assertIn('audio-and-offset-equivalence-not-asserted', mapped({'7:5': RAW})['limitations'])

    def test_timing_unknown_directives_and_comments_are_preserved(self):
        for extra in (b'#SCROLL 2\n', b'#UNKNOWN 1\n', b'// annotation\n'):
            self.assertNotEqual(source_revision(RAW, 5), source_revision(RAW + extra, 5))
        self.assertNotEqual(source_revision(RAW, 5), source_revision(RAW.replace(b'120', b'121'), 5))
        with self.assertRaises(ValueError):
            source_revision(RAW, 5, omit_translation=['BPM'])
        inside = RAW.replace(b'1234,', b'TITLEZH:not chart metadata\n1234,')
        self.assertEqual(mapped({'7:5': inside})['identityStatus'], 'unavailable')

    def test_source_hash_alone_only_proves_explicit_ledger_branch(self):
        hashed = hashlib.sha256(RAW).hexdigest()
        self.assertEqual(mapped(source_hashes={'7:5': hashed})['identityStatus'], 'unavailable')
        snapshot, authority, rules = fixture()
        item = snapshot.charts[0]
        item.chart_revision = ledger_revision(hashed, 5)
        item.chart_identity = score_identity(item.chart_revision, rules[0])
        row = map_snapshot(snapshot, authority, rules, source_hashes={'7:5': hashed})['charts']['7:5']
        self.assertEqual(row['identityStatus'], 'verified')
        self.assertEqual(row['revisionMethod'], 'producer-ledger-exact-source-hash')

    def test_rules_mismatch_is_local_and_revision_stays_separate(self):
        snapshot, authority, rules = fixture()
        rules[0]['ok_points'] = 490
        row = map_snapshot(snapshot, authority, rules, sources={'7:5': RAW})['charts']['7:5']
        self.assertEqual(row['revisionStatus'], 'verified')
        self.assertEqual(row['scoreStatus'], 'mismatch')
        self.assertEqual(row['identityStatus'], 'mismatch')

    def test_ledger_metadata_projection_preserves_retained_source_bytes(self):
        snapshot, authority, rules = fixture()
        item = snapshot.charts[0]
        hashed = hashlib.sha256(RAW).hexdigest()
        item.chart_revision = ledger_revision(hashed, 5)
        item.chart_identity = score_identity(item.chart_revision, rules[0])
        raw = RAW + b'TITLEZH:Translation\n'
        row = map_snapshot(snapshot, authority, rules, sources={'7:5': raw})['charts']['7:5']
        self.assertEqual(row['identityStatus'], 'verified')
        self.assertEqual(row['producerSourceHash'], hashed)
        self.assertEqual(row['sourceHash'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(row['transformedMetadata'], ['TITLEZH'])
        # Conversion of retained line endings is not a permitted projection.
        row = map_snapshot(snapshot, authority, rules, sources={'7:5': raw.replace(b'\n', b'\r\n')})['charts']['7:5']
        self.assertEqual(row['identityStatus'], 'unavailable')

    def test_ambiguous_rules_and_catalog_relabel_fail_closed(self):
        snapshot, authority, rules = fixture()
        conflict = dict(rules[0], max_combo=5)
        row = map_snapshot(snapshot, authority, rules + [conflict], sources={'7:5': RAW})['charts']['7:5']
        self.assertIn('ambiguous_score_rule', row['reasonCodes'])
        authority['charts']['7:5']['chartId'] = 'song:8:course:5'
        row = map_snapshot(snapshot, authority, rules, sources={'7:5': RAW})['charts']['7:5']
        self.assertEqual(row['catalogIdentityStatus'], 'unavailable')

    def test_source_binding_mismatch_and_missing_input_are_not_identity(self):
        self.assertEqual(mapped()['catalogIdentityStatus'], 'verified')
        self.assertEqual(mapped()['identityStatus'], 'unavailable')
        row = mapped({'7:5': RAW}, {'7:5': 'f' * 64})
        self.assertIn('source_hash_mismatch', row['reasonCodes'])

    def test_one_bad_row_does_not_close_good_chart(self):
        snapshot, authority, rules = fixture()
        other = deepcopy(snapshot.charts[0]);other.song_id = 8
        snapshot.charts += (other,)
        report = map_snapshot(snapshot, authority, rules, sources={'7:5': RAW})
        self.assertEqual(report['coverage']['inputCharts'], 2)
        self.assertEqual(report['charts']['7:5']['identityStatus'], 'verified')
        self.assertEqual(report['charts']['8:5']['identityStatus'], 'unavailable')

    def test_course_enum_is_producer_ura_and_unsupported_is_unknown(self):
        import json
        structure = ['BPM:120', 'COURSE:Edit', 'LEVEL:9', '#START', '1234,', '#END']
        expected = hashlib.sha256(json.dumps(['Ura', 5, structure], ensure_ascii=False,
            separators=(',', ':')).encode()).hexdigest()
        self.assertEqual(source_revision(RAW, 5), expected)
        with self.assertRaises(ValueError):
            source_revision(RAW, 2)
