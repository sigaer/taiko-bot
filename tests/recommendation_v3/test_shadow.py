"""Integrated candidate, optimizer, provenance, authorized preview and feedback."""
import copy
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sakura_taiko_core.rating import v2
from taiko_bot.overall_rating_recommendation import recommend
from taiko_bot.recommendation_v3 import artifacts, pilot
from taiko_bot.recommendation_v3.catalog import Catalog, PROFILE, token
from taiko_bot.recommendation_v3.feedback import Ledger
from taiko_bot.recommendation_v3.history import reconstruct
from taiko_bot.recommendation_v3.shadow import compare
from taiko_bot.recommendation_v3.targets import Session
from scripts.recommendation_v3.manifest import package
from test_personal import CHART, LINE, record


class Shadow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        songs = {(i, 4): replace(CHART, song_id=i) for i in range(1, 26)}
        refs = v2._calc_full_score_refs_for_snapshot('', tuple(songs.values()))
        charts = {k: dict(id=token(k), stars=8, constant=8, revision='a'*64,
                          tjaHash=None, tjaComplete=False, featureVersion=None) for k in songs}
        self.cat = Catalog('f'*64, {}, songs, {}, {}, refs, set(songs),
                           {k: LINE for k in songs}, charts)
        self.rows = [record(i, 900000, 5) for i in range(1, 24)]
        self.rows[-1] = record(23, 880000)
        self.models = artifacts.Models({}, {k: [dict(low=-10000, high=50000,
            n=50, accounts=15, p=.65)] for k in ('new', 'played', 'mature')}, {'group': 'c'*64}, 100)

    def run_pair(self, **kw):
        return compare(self.cat, self.rows, self.models, 1000, **kw)

    def test_frozen_comparison_and_marginals(self):
        snapshot = copy.deepcopy(self.rows)
        pair = self.run_pair()
        self.assertEqual(pair['v2'], recommend(snapshot, self.cat.songs, self.cat.available, {},
                                               PROFILE, self.cat.refs).rows)
        self.assertEqual(snapshot, self.rows)
        json.dumps(pair, allow_nan=False)
        rows = pair['candidate']
        self.assertEqual(len(rows), 20)
        self.assertEqual(len({r['family'] for r in rows}), 20)
        current = pair['currentRating']
        for row in rows:
            self.assertEqual(row['pool'], 'B20')
            self.assertEqual(row['marginal']['currentRating'], current)
            current = row['marginal']['targetRating']
            self.assertGreater(row['marginal']['gain'], 0)
            self.assertGreater(row['main']['score'], row['currentScore'])
            self.assertAlmostEqual(row['main']['expected'], .65 * row['main']['rating']['gain'])
            self.assertEqual(len(row['evidenceId']), 64)
        with self.assertRaises(ValueError):
            compare(self.cat, snapshot, self.models, 99)
        blocked = rows[0]['family']
        other = self.run_pair(feedback={blocked: {'choice': 'REJECT'}})
        self.assertNotIn(blocked, [r['family'] for r in other['candidate']])

    def test_target_boundaries_and_unknowns(self):
        self.rows[0] = record(1, 759000)
        self.rows[1] = record(2, 760000)
        self.rows[2]['ng_cnt'] = 0
        models = artifacts.Models({}, {}, {}, 0)
        session = Session(self.cat, self.rows, models)
        self.assertIsNone(session.candidate((1, 4)))
        self.assertIsNone(session.candidate((3, 4)))
        self.assertIsNotNone(session.candidate((2, 4)))
        self.rows[0]['clear_cnt'] = 1
        session = Session(self.cat, self.rows, models)
        self.assertIsNotNone(session.candidate((1, 4)))
        new = session.candidate((24, 4))
        self.assertTrue(new['prediction']['firstChallenge'])
        self.assertTrue(all(t['score'] >= 760000 and t['probability'] is None for t in new['targets']))
        self.assertIn('首次挑战预测', pilot.render([dict(new, main=new['targets'][-1],
                                                    stable=None, stretch=None)], 'demo'))

    def test_two_artifacts_and_review_hash(self):
        import hashlib
        folder = self.root
        common = dict(version='v3-model/1', producer='taiko-agent/recommendation-v3/1',
                      ratingBasis=PROFILE, catalogHash=self.cat.revision, source='wahlap',
                      accounts=20, inputHash='f'*64, ratingBinWidth=.5, medianConfidence=.95,
                      referenceFold=1, cohorts={}, observedRange=[10, 30],
                      calibration=dict(played=[], mature=[], new=[]))
        group = dict(common, cutoff=50)
        row = dict(rating=10, style='均衡', radius=.5, n=10, groupAccounts=20, coverage=.5,
                   ci=[800000, 940000], p10=790000, p25=810000, p50=880000, p75=910000, p90=950000)
        group['cohorts'] = {'1:4': [row]}
        raw = json.dumps(group).encode()
        cal = dict(common, cutoff=100, observedRange=[52, 97], cohortHash=hashlib.sha256(raw).hexdigest(),
                   calibration=self.models.calibration)
        (folder / 'group.json').write_bytes(raw)
        path = folder / 'calibration.json'
        path.write_text(json.dumps(cal))
        pin = package(folder, 200)

        def load(at=120, approval=pin):
            return artifacts.load_pair(folder, self.cat, at, approval=approval)

        data = load()
        self.assertEqual(data.match((1, 4), 10.1, '均衡'), row)
        self.assertIsNone(data.match((1, 4), 10.1, '体力'))
        self.assertIsNone(data.match((1, 4), 10.25, '均衡'))
        self.assertIsNone(data.probability('mature', 50000))
        self.assertEqual(data.probability('played', -10000)['p'], .65)
        for at in (99, 200):
            self.assertRaises(ValueError, load, at)
        self.assertRaises(ValueError, load, 130, 'wrong')
        path.write_text(json.dumps(cal) + ' ')
        self.assertRaises(ValueError, load)
        cal['calibration']['new'][0]['accounts'] = 9
        path.write_text(json.dumps(cal))
        self.assertRaises(ValueError, load, 125, package(folder, 200))

    def test_private_feedback_results(self):
        ledger = Ledger(self.root, 'a', 'p')
        pair = self.run_pair()
        session = ledger.offer(pair)
        for kind in ('ACCEPT', 'ATTEMPT', 'ADJUST', 'REJECT'):
            ledger.record(session, 1, kind, 1001, 903000 if kind == 'ADJUST' else None)
        row = pair['candidate'][0]
        pref = ledger.preferences(1005)[row['family']]
        self.assertEqual(pref['choice'], 'REJECT')
        self.assertEqual(pref['adjusted'], 903000)
        other = Ledger(self.root, 'a', 'other')
        self.assertRaises(ValueError, other.record, session, 1, 'ACCEPT', 1010)
        self.assertRaises(ValueError, ledger.record, session, 1, 'RESULT', 1010)
        ledger.observe(self.cat, self.rows, 1010)
        self.assertFalse(ledger.results())
        new = record(row['key'][0], 950000, 6)
        new['update_datetime'] = datetime.fromtimestamp(1015, timezone.utc).isoformat()
        ledger.observe(self.cat, [new], 1020)
        ledger.observe(self.cat, [new], 1021)
        result, = ledger.results()
        self.assertTrue(result['hit'])
        self.assertEqual(result['error'], 950000 - row['prediction']['predictedScore'])
        self.assertEqual(result['gain'], row['main']['rating']['gain'])
        self.assertEqual(result['p'], row['main']['probability'])
        self.assertEqual(result['evidenceId'], row['evidenceId'])
        self.assertFalse(other.results())
        from scripts.recommendation_v3.feedback_export import labels
        def export(cutoff):
            return labels(ledger.path, cutoff, 'c'*64, self.cat.revision, 1)['observations']
        self.assertFalse(export(1020))
        label, = export(1021)
        self.assertTrue(label['hit'])
        self.assertEqual(label['margin'], row['main']['margin'])
        self.assertNotIn('actual', label)
        self.assertNotIn('subject', label)

    def test_preview_gate_and_copy(self):
        principal = next(str(i) for i in range(100) if not artifacts.cohort_member(i))
        current = dict(_meta=dict(source='wahlap', source_account=principal), songs=self.rows)
        args = ([], 'a', principal, current, self.root, self.root, lambda: None)
        with patch.dict(os.environ, {}, clear=True):
            self.assertIn('未开放', pilot.handle(*args))
            self.assertFalse(list(self.root.iterdir()))
        with patch.dict(os.environ, TAIKO_V3_REVIEWERS='a', TAIKO_V3_APPROVED_SHA256='pin',
                        TAIKO_V3_BUNDLE='model'), patch.object(pilot, 'load', return_value=self.cat), \
                patch.object(pilot, 'load_pair', return_value=self.models):
            text = pilot.handle(*args)
            self.assertIn('Rating +', text)
            self.assertIn('把握', text)
            self.assertNotIn('cohort', text)
            self.assertNotIn('calibration', text)
            current['_meta']['source'] = 'manual'
            self.assertEqual(pilot.handle(*args), pilot.UNAVAILABLE)

    def test_background_rejects_different_snapshot(self):
        from taiko_bot.recommendation_v3 import background
        from types import SimpleNamespace
        cat = self.cat
        served = recommend(self.rows, cat.songs, cat.available, {}, PROFILE, cat.refs)
        user = next(str(i) for i in range(100) if not artifacts.cohort_member(i))
        private = SimpleNamespace(authorized_target=SimpleNamespace(user_id=user),
            current=dict(_meta=dict(source='wahlap', source_account=user), songs=self.rows))
        inputs = dict(songs=cat.songs, refs=cat.refs, defaults={}, available=cat.available)
        args = private, 20, served, self.root, self.root, 'pin', 1000
        with patch.dict(os.environ, TAIKO_V3_BUNDLE='model'), patch.object(background, 'load',
                return_value=cat), patch.object(background, 'load_pair', return_value=self.models):
            self.assertRaises(ValueError, background.capture, *args, dict(inputs, available=set()))
            background.capture(*args, inputs)
            file, = (self.root/'recommendation-v3'/'shadow').glob('*.json')
            self.assertEqual(len(json.loads(file.read_bytes())['candidate']), 20)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_history_cutoff_and_reset(self):
        files = {f'history/data_2026110{i}_120000_000000.json':
                 dict(_meta=dict(source='wahlap', source_account='a', full=i == 1), songs=[record(i)])
                 for i in range(1, 6)}
        files[list(files)[2]]['_meta']['source_account'] = 'other'
        series = list(reconstruct(files, files.get, 'a', 2000000000))
        self.assertEqual([len(r) for _, r, _ in series], [1, 2])
        self.assertEqual(len(list(reconstruct(files, files.get, 'a', series[1][0]))), 1)
