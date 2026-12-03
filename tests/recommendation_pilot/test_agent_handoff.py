import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from taiko_bot.recommendation_pilot.agent_cohort import parse_agent_artifact, AgentSnapshot
from taiko_bot.recommendation_pilot.cohort import load_artifact
from taiko_bot.recommendation_pilot.models import run_models
from taiko_bot.recommendation_pilot.owner_reviews import (
    FIELDS, load_owner_reviews, pending_legacy_cases, review_summary, attach_prior_reviews,
)
from fixtures import model_rows


def native():
    return dict(schemaVersion='r5.1.3/cohort-v1', scope='CN-frozen-R3-ruleset',
        asOf='2026-11-22T19:42:28', units='同谱为国行总分；宽组为扣滚奏击打率',
        ratingMatch='V1 AI Top20 核相近玩家', range=['2026-07-12T21:14:31','2026-11-22T19:09:27'],
        bandwidth=1.0, snapshot='a'*64, rating=10.0, sourceManifest='b'*64,
        broad=dict(nAccounts=30, dates=['2026-07-12T21:14:31','2026-11-22T19:02:56'],
                   groups={'4:10': dict(n=25, precision=[.8,.9,.95])}),
        charts={'21:4': dict(chartIdentity='c'*64, chartRevision='d'*64, n=60,
                            effective_sample_size=45.5, q25_score=850000,
                            median_score=900000, q75_score=950000)})


def package(data=None, *, tamper=False, extra=False):
    contents = {'cohort-v1.json': json.dumps(data or native()).encode(),
                'cohort.schema.json': b'{"$id":"urn:taiko-agent:r5.1.3:cohort:v1"}',
                '读取说明.md': '# Synthetic producer notes; never executed'.encode()}
    hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in contents.items()}
    if tamper: contents['cohort-v1.json'] += b' '
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, raw in contents.items(): archive.writestr(name, raw)
        archive.writestr('SHA256.json', json.dumps(hashes))
        if extra: archive.writestr('../private-player-data.json', '{}')
    return buffer.getvalue()


class NativeAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'aggregate'

    def test_native_json_and_zip_share_semantics_and_verify_package_hash(self):
        self.path.write_text(json.dumps(native()))
        direct = load_artifact(self.path)
        self.path.write_bytes(package())
        zipped = load_artifact(self.path)
        self.assertIsInstance(zipped, AgentSnapshot)
        self.assertEqual(direct.charts, zipped.charts)
        self.assertFalse(direct.package_hashes_verified)
        self.assertTrue(zipped.package_hashes_verified)

    def test_metadata_preserved_without_inventing_required_evidence(self):
        data = native(); snapshot = parse_agent_artifact(data)
        self.assertEqual(snapshot.rating_center, 10.0)
        self.assertEqual(snapshot.bandwidth, 1.0)
        self.assertEqual(snapshot.charts[0].chart_revision, 'd'*64)
        self.assertEqual(snapshot.broad_groups[0][2], (.8,.9,.95))
        diagnostic = snapshot.diagnostics()
        self.assertEqual(diagnostic['sampleGates']['chartPlayersExceedBroadAccounts'], 1)
        self.assertEqual(diagnostic['calibrationEligibleCharts'], 0)
        self.assertIn('median_confidence_interval_missing', diagnostic['blockers'])
        self.assertIn('matched_pool_coverage_missing', diagnostic['blockers'])
        self.assertNotIn('rating_center', diagnostic)

    def test_cannot_use_single_center_snapshot_as_rating_interval_or_identity_map(self):
        snapshot = parse_agent_artifact(native())
        for rating in (9, 10, 11, 0, 20):
            result = run_models(model_rows(), artifact=snapshot, rating_position=rating,
                                catalog_revision=snapshot.source_manifest)
            self.assertTrue(all(rows == model_rows() for rows in result.values()))
        self.assertIsNone(snapshot.canonical(21, 4))
        self.assertIsNone(snapshot.lookup('c'*64, 'V1 AI Top20 核相近玩家', 10,
                                          catalog_revision='b'*64))

    def test_strict_privacy_on_every_native_data_object(self):
        for path in ('root','broad','group','chart'):
            data = native()
            target = {'root':data, 'broad':data['broad'], 'group':data['broad']['groups']['4:10'],
                      'chart':data['charts']['21:4']}[path]
            target['playerHMAC'] = 'not-allowed'
            with self.subTest(path=path), self.assertRaises(ValueError): parse_agent_artifact(data)

    def test_reject_invalid_counts_quantiles_definitions_and_ambiguous_chart_identity(self):
        for field, value in [('n',True), ('effective_sample_size',61), ('median_score',1000001),
                             ('chartIdentity','opaque-unknown'), ('q25_score',float('nan'))]:
            data = native(); data['charts']['21:4'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): parse_agent_artifact(data)
        data = native(); data['charts']['22:4'] = dict(data['charts']['21:4'])
        with self.assertRaises(ValueError): parse_agent_artifact(data)
        data = native(); data['units'] = 'precision-is-score'
        with self.assertRaises(ValueError): parse_agent_artifact(data)

    def test_wrong_archive_hash_extra_path_and_malformed_zip_fail_closed(self):
        for raw in (package(tamper=True), package(extra=True), b'PK\x03\x04invalid'):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError): load_artifact(self.path)

    def test_duplicate_json_fields_in_native_snapshot_rejected(self):
        raw = json.dumps(native())
        self.path.write_text(raw.replace('"rating": 10.0', '"rating": 10.0, "rating": 11.0'))
        with self.assertRaises(ValueError): load_artifact(self.path)

    def test_snapshot_date_range_and_kernel_validation(self):
        for field, value in [('bandwidth',0), ('asOf','unknown'), ('range',['2026-11-25','2026-11-22']),
                             ('range',['2026-11-25','2026-11-26'])]:
            data = native(); data[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): parse_agent_artifact(data)


class PriorOwnerReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'reviews.csv'

    def write(self, rows):
        with self.path.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, FIELDS); writer.writeheader(); writer.writerows(rows)

    def rows(self):
        return [dict(case_id='general-pb-21-4', iteration_id='iteration-03', output_type='recommendation',
                     judgment='看后面几列', issue_category='', owner_correction='最好显示目标分数', owner_notes='合成评价'),
                dict(case_id='ranking-random-01', iteration_id='iteration-03', output_type='random',
                     judgment='Pending', issue_category='', owner_correction='', owner_notes='留空')]

    def test_completed_reviews_are_reused_in_legacy_queue_and_pending_not_completed(self):
        self.write(self.rows()); reviews, digest = load_owner_reviews(self.path)
        self.assertEqual(review_summary(reviews)['reviewed'], 1)
        self.assertEqual(review_summary(reviews)['pending'], 1)
        self.assertEqual(review_summary(reviews)['quantitativeLabelCount'], 0)
        self.assertEqual(len(digest), 64)
        self.assertEqual([r['case_id'] for r in pending_legacy_cases(reviews)], ['ranking-random-01'])

    def test_no_case_equivalence_inferred_from_chart_id_or_csv_case_id(self):
        self.write(self.rows()); reviews, _ = load_owner_reviews(self.path)
        queue = [dict(caseKey='new-bot-output', review=None, status='pending')]
        unchanged = attach_prior_reviews(queue, reviews, {})
        self.assertEqual(unchanged, queue)
        reused = attach_prior_reviews(queue, reviews, {'new-bot-output':reviews[0].key})
        self.assertEqual(reused[0]['status'], 'reused')
        self.assertEqual(reused[0]['review']['owner_correction'], '最好显示目标分数')
        self.assertIsNone(queue[0]['review'])
        self.assertEqual(attach_prior_reviews(queue, reviews, {'new-bot-output':reviews[1].key}), queue)

    def test_review_revision_changes_but_logical_case_key_does_not(self):
        rows = self.rows(); self.write(rows); before, _ = load_owner_reviews(self.path)
        rows[0]['owner_notes'] = '合成补充说明'; self.write(rows); after, _ = load_owner_reviews(self.path)
        self.assertEqual(before[0].key, after[0].key)
        self.assertNotEqual(before[0].revision, after[0].revision)

    def test_ambiguous_duplicate_unknown_columns_and_unreviewed_placeholder_rejected(self):
        rows = self.rows(); self.write(rows + rows[:1])
        with self.assertRaises(ValueError): load_owner_reviews(self.path)
        self.path.write_text('playerId,score\nprivate,900000\n')
        with self.assertRaises(ValueError): load_owner_reviews(self.path)
        rows = self.rows(); rows[0].update(owner_notes='留空',owner_correction='')
        self.write(rows); reviews,_ = load_owner_reviews(self.path)
        self.assertFalse(reviews[0].reviewed)

    def test_unknown_mapping_references_are_rejected(self):
        self.write(self.rows()); reviews,_ = load_owner_reviews(self.path)
        queue = [dict(caseKey='new', review=None, status='pending')]
        with self.assertRaises(ValueError): attach_prior_reviews(queue, reviews, {'new':'unknown'})
        with self.assertRaises(ValueError): attach_prior_reviews(queue, reviews, {'unknown':reviews[0].key})
