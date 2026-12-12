"""Instrumentation must not change result order, leak labels, or mask a failed fork."""
import json
import os
import unittest
from unittest.mock import patch

from scripts.recommendation_pilot.stage_profile import instrument
from taiko_bot.portfolio import score_inputs as scoring, score_parallel as parallel


@unittest.skipUnless(hasattr(os, 'memfd_create'), 'Linux QA worker')
class StageProfileTests(unittest.TestCase):
    def test_serial_privacy_and_restore(self):
        original = scoring.score_splits
        with instrument() as result:
            output = scoring.score_splits(['secret-a', 'secret-b'], lambda key: {key: 'private'})
        self.assertIs(scoring.score_splits, original)
        self.assertEqual(list(output), ['secret-a', 'secret-b'])
        self.assertEqual(result['children'], [])
        self.assertEqual(result['parent']['spans']['context']['calls'], 2)
        self.assertNotIn('secret', json.dumps(result))
        self.assertNotIn('private', json.dumps(result))
        with self.assertRaises(ValueError), instrument():
            raise ValueError
        self.assertIs(scoring.score_splits, original)

    def test_fallback(self):
        with patch.object(parallel, '_can_fork', return_value=True), \
                patch.object(parallel, 'worker_count', return_value=2), \
                patch.object(parallel, '_parallel', side_effect=OSError), \
                self.assertLogs(parallel.LOG, level='WARNING'), instrument() as report:
            self.assertEqual(scoring.score_splits(['a', 'b'], lambda k: {k: 1}), {'a': 1, 'b': 1})
        self.assertTrue(report['fallback'])
        self.assertEqual(len(report['parent']['splits']), 2)

    def test_parallel_multiple_contexts_per_process(self):
        for count in (2, 4):
            with self.subTest(workers=count):
                self.check_parallel(count)

    def check_parallel(self, count):
        with parallel.calculation_process(), patch.object(parallel, 'worker_count', return_value=count):
            if not parallel._can_fork():
                self.skipTest('run in single-threaded QA interpreter')
            contexts = ['secret-' + str(i) for i in range(4)]
            def compute(key):
                return {key: 'private' * 5000}
            expected = scoring.score_splits(contexts, compute)
            with instrument() as report:
                result = scoring.score_splits(contexts, compute)
            self.assertEqual(list(expected.items()), list(result.items()))
            self.assertFalse(report['fallback'])
            self.assertEqual(len(report['children']), count)
            self.assertEqual(report['parent']['splits'], [])
            self.assertEqual(sorted(s['index'] for c in report['children'] for s in c['splits']), list(range(4)))
            self.assertEqual(sorted(t['size'] for c in report['children'] for t in c['transfers']),
                             sorted(t['size'] for t in report['parent']['transfers']))
            for child in report['children']:
                self.assertGreater(child['endNs'], child['startNs'])
                self.assertEqual(child['spans']['pickle.dump']['calls'], 4 // count)
            self.assertNotIn('secret', json.dumps(report))
            self.assertNotIn('private', json.dumps(report))

    def test_explanation_counts_include_vector_rows_and_scalar_calls(self):
        from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex
        rows = [dict(familyId=i, canonicalChartId=i, features={'a': i, 'b': i}) for i in range(60)]
        target = dict(familyId='new', features={'a': 0, 'b': 0})
        with instrument() as report:
            for size in (10, 60):
                index = NeighborIndex(rows[:size], {'a': 1, 'b': 1})
                for radius in (2, 4, 1):
                    index.nearest(target, radius=radius)
        spans = report['parent']['spans']
        self.assertEqual(spans['NeighborIndex._explain']['calls'], 5)
        self.assertEqual(spans['NeighborIndex._explain_many']['calls'], 2)
        self.assertEqual(spans['NeighborIndex._explain_many']['rows'], 5)

    def test_driver_unwraps_before_material_and_rotation_comparison(self):
        for both in (False, True):
            with self.subTest(profile_both=both):
                self.check_driver(both)

    def test_evidence_driver(self):
        for mode in ('time', 'count'):
            with self.subTest(mode=mode):
                self.check_driver(False, mode)

    def check_driver(self, both, mode=None):
        from datetime import datetime, timezone
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from scripts.recommendation_pilot import benchmark_material_reuse as driver
        from taiko_bot.portfolio import policy
        from test_batch_r21 import material, score

        # Run the isolated worker protocol with a fixed synthetic generator.
        loader = driver.LOADER.replace('at=datetime.fromisoformat', """
def synthetic(**kwargs):
 import json
 from types import SimpleNamespace
 from taiko_bot.portfolio import score_inputs as scoring, contracts
 chart = contracts.ChartContext('private', 'f', 'test', 4, 8, 1, {{}}, {{}})
 snapshot = contracts.PlayerSnapshot('p', 'fp', 'catalog', 'at', [chart], {{}})
 scoring._decisions([], dict(V1=SimpleNamespace(base=SimpleNamespace(samples=[]))), None, None, None, {{}}, {{}}, set())
 updated = scoring.replace(chart, evidence=dict(contracts.plain(chart.evidence), prediction={{'p': 1}}))
 scoring.replace(snapshot, charts=[updated])
 return json.loads({payload!r})
r3_generator.generate=synthetic
at=datetime.fromisoformat""".format(payload=json.dumps(dict(material(), policyVersion=policy.R3))))
        with TemporaryDirectory() as temp, patch.dict(os.environ, QA_RUN_TMPDIR=temp, QA_EVIDENCE_DIR=temp), \
                patch.object(driver, 'LOADER', loader), patch.object(policy, 'material_key', return_value='key'), \
                patch('builtins.print'):
            root = Path(temp)
            (root/'inputs').mkdir()
            (root/'inputs/catalog.json').write_text('{}')
            args = SimpleNamespace(candidate=driver.ROOT, baseline=driver.ROOT, profile_stages=True,
                                   rounds=2, reuse_baseline_worker=True, profile_both=both, profile_evidence=mode)
            case = dict(root=temp, songs=temp, player='private', current=score(910000), policy=policy.R3)
            driver.measure(args, [case], datetime.now(timezone.utc), 'test')
            filename = f'evidence-{mode}.json' if mode else 'stage-profile.json'
            report = json.loads((root/filename).read_text())
        rows = report['measurements']
        self.assertEqual([r['cold'] for r in rows], [True, True, False, False])
        self.assertEqual(len({r['materialSHA256'] for r in rows}), 1)
        self.assertTrue(all(r['exact'] and r['replayExact'] for r in rows))
        key = 'evidence' if mode else 'stages'
        self.assertEqual([key in r for r in rows], [both, True, True, both])
        if mode:
            for row in rows:
                if key in row:
                    self.assertEqual(row[key]['charts'], 1)
                    self.assertEqual(row[key]['mode'], mode)
