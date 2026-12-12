"""Parent-only QA probes preserve immutable evidence and keep data out of reports."""
from copy import deepcopy
import gc
import json
import unittest
from unittest.mock import patch

from scripts.recommendation_pilot.benchmark_evidence import attach
from scripts.recommendation_pilot.evidence_profile import instrument
from taiko_bot.portfolio import contracts, frozen_mapping, score_inputs


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.chart = contracts.ChartContext('private-id', 'f', 'test', 4, 8, 1, {}, {'rhythm': {'a': 1}})
        self.snapshot = contracts.PlayerSnapshot('p', 'fp', 'c', 'time', [self.chart], {})
        self.shared = [{'nested': 1}]
        self.rhythm = {'matches': [('a', 1.)]}
        self.graph = dict(decision=dict(personalRhythm=deepcopy(self.rhythm), quality={'q': [1]}),
                          personal_rhythm=self.rhythm, prediction=dict(a=self.shared, b=self.shared))
        self.graph['private-key'] = 'private-value'
        self.decisions = {'private-id': self.graph}

    def replay(self, mode):
        with patch.object(score_inputs, '_decisions', return_value=self.decisions):
            with instrument(mode) as probe:
                decisions = score_inputs._decisions()
                result = attach(self.snapshot, decisions)
        report = probe.report()
        self.assertNotIn('private', json.dumps(report))
        self.assertEqual(report['charts'], 1)
        return result, report

    def test_unchanged_output_and_scope(self):
        expected = attach(self.snapshot, self.decisions)
        timed, report = self.replay('time')
        counted, _ = self.replay('count')
        self.assertEqual(expected, timed)
        self.assertEqual(expected, counted)
        spans = report['spans']
        self.assertEqual(sum(report['exclusiveNs'].values()), spans['attachment']['wallNs'])
        self.assertTrue(all(n >= 0 for n in report['exclusiveNs'].values()))
        for label in ('plain', 'chartReplace', 'snapshotReplace', 'personal_rhythm', 'decision.personalRhythm'):
            self.assertEqual(spans[label]['calls'], 1)
        self.assertGreaterEqual(spans['chartReplace']['wallNs'], spans['decision']['wallNs'])
        self.shared[0]['nested'] = 9
        self.assertEqual(timed.charts[0].evidence['prediction']['a'][0]['nested'], 1)

    def test_references_not_equality(self):
        _, report = self.replay('count')
        branches = report['branches']
        self.assertEqual(report['rhythmPairs'], {'equalCopy': 1})
        # Shared prediction list is visited twice but its nested mapping is frozen once.
        self.assertEqual(report['actual']['mappings'], report['totals']['mappings'] - 1)
        self.assertLess(report['actual']['visits'], report['totals']['visits'])
        self.assertEqual(branches['prediction']['revisits'], 2)
        self.assertEqual(branches['personal_rhythm']['revisits'], 1)  # deepcopy reuses immutable tuple
        for branch in branches.values():
            self.assertEqual(branch['containers'], branch['unique'] + branch['revisits'])
        self.graph['decision']['personalRhythm'] = self.rhythm
        self.assertEqual(self.replay('count')[1]['rhythmPairs'], {'sameObject': 1})
        self.graph['decision']['personalRhythm'] = {}
        self.assertEqual(self.replay('count')[1]['rhythmPairs'], {'different': 1})

    def test_gc_and_cleanup_even_on_failure(self):
        original = (score_inputs.replace, frozen_mapping.freeze, contracts.plain, list(gc.callbacks))
        with self.assertRaisesRegex(RuntimeError, 'test failure'), instrument('time') as probe:
            probe.begin()
            gc.collect(0)
            self.assertGreater(probe.gc[0]['calls'], 0)
            class Broken(list):
                def __iter__(self):
                    raise RuntimeError('test failure')
            score_inputs.replace(self.chart, evidence={'prediction': Broken([1])})
        self.assertEqual(original, (score_inputs.replace, frozen_mapping.freeze, contracts.plain, gc.callbacks))

    def test_count_only_records_read_sizes_and_restores_pickle(self):
        from io import BytesIO
        import pickle
        from taiko_bot.portfolio import score_parallel
        stream = BytesIO()
        with instrument('count') as probe:
            score_parallel.pickle.dump({'private': 7}, stream, protocol=pickle.HIGHEST_PROTOCOL)
            size = stream.tell()
            stream.seek(0)
            self.assertEqual(score_parallel.pickle.load(stream), {'private': 7})
        self.assertIs(score_parallel.pickle, pickle)
        self.assertEqual(probe.report()['pickleBytes'], [size])
        self.assertNotIn('private', json.dumps(probe.report()))

    def test_idle_has_no_spans(self):
        with instrument('time') as probe:
            contracts.plain(self.snapshot)
        self.assertEqual(probe.report()['spans'], {})
