"""Freeze one chart at a time, with a single owner for each mutable decision."""
from copy import deepcopy
import gc
import pickle
from types import MappingProxyType
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import contracts, score_parallel
from taiko_bot.recommendation_pilot.target_acceptance_r191 import refine, refine_owned
from taiko_bot.recommendation_pilot.target_engine_r19 import select_targets
from test_acceptance_r191 import challenge_inputs, NOW


class EvidenceSharing(unittest.TestCase):
    def test_refinement_agrees_with_detached_api_and_shares_rhythm_through_pickle(self):
        row, pair, quality, rhythm, structure, errors = challenge_inputs()
        rhythm['perModel']['V1']['matches'] = [{'differences': [('speed', 0.25)]}]
        args = (pair, quality, rhythm, structure, errors)
        decision = select_targets(row, pair, quality, rhythm, variant='Full Model',
                                  ceiling=row['scoreCeiling'], as_of=NOW)
        before = deepcopy((args, decision))
        detached = refine(row, decision, *args, as_of=NOW)
        self.assertEqual((args, decision), before)
        self.assertIsNot(detached['personalRhythm'], rhythm)
        result = refine_owned(row, decision, *args, as_of=NOW)
        self.assertEqual(result, detached)
        self.assertEqual(args, before[0])
        graph = dict(decision=result, personal_rhythm=rhythm, prediction=pair)
        for raw in (graph, pickle.loads(pickle.dumps(graph))):
            self.assertIs(raw['decision']['personalRhythm'], raw['personal_rhythm'])
            frozen = contracts.freeze(raw)
            self.assertIs(frozen['decision']['personalRhythm'], frozen['personal_rhythm'])
            self.assertEqual(contracts.plain(frozen), contracts.plain(graph))

    def test_aliases_detach_and_equal_but_distinct_containers_stay_separate(self):
        shared = [{'score': 1}]
        graph = {'a': shared, 'b': shared, 'c': deepcopy(shared), 'nested': (shared,)}
        first = contracts.freeze(graph)
        self.assertIs(first['a'], first['b'])
        self.assertIs(first['a'], first['nested'][0])
        self.assertIsNot(first['a'], first['c'])
        shared[0]['score'] = 2
        second = contracts.freeze(graph)
        self.assertEqual(first['b'][0]['score'], 1)
        self.assertEqual(second['b'][0]['score'], 2)
        self.assertIsNot(first['a'], second['a'])
        with self.assertRaises(TypeError):
            first['a'][0]['score'] = 3
        raw = contracts.plain(first)
        raw['a'][0]['score'] = 7
        self.assertEqual(raw['b'][0]['score'], 1)

    def test_external_proxy_and_tuple_must_own_nested_mutable_values(self):
        mutable = [7]
        raw = {'x': ('feature', mutable), 'y': ('feature', 0.125)}
        result = contracts.freeze(MappingProxyType(raw))
        mutable.clear()
        self.assertEqual(result['x'], ('feature', (7,)))
        self.assertIs(result['y'], raw['y'])


class EvidenceCollection(unittest.TestCase):
    def test_worker_restores_and_collects_even_on_error(self):
        self.assertTrue(gc.isenabled())
        with patch.object(score_parallel, '_isolated_worker', return_value=True), \
                patch.object(gc, 'collect', wraps=gc.collect) as collect:
            for failure in (False, True):
                try:
                    with score_parallel.evidence_collection():
                        self.assertFalse(gc.isenabled())
                        if failure:
                            raise ValueError('intentional')
                except ValueError:
                    self.assertTrue(failure)
                self.assertTrue(gc.isenabled())
            self.assertEqual(collect.call_count, 2)

    def test_nonworker_threads_and_already_disabled_are_untouched(self):
        with patch.object(gc, 'collect') as collect:
            with score_parallel.evidence_collection():
                self.assertTrue(gc.isenabled())
            with score_parallel.calculation_process(), patch.object(score_parallel.os, 'listdir', return_value=['1', '2']):
                with score_parallel.evidence_collection():
                    self.assertTrue(gc.isenabled())
            gc.disable()
            try:
                with score_parallel.calculation_process(), score_parallel.evidence_collection():
                    self.assertFalse(gc.isenabled())
                self.assertFalse(gc.isenabled())
            finally:
                gc.enable()
            collect.assert_not_called()


class ComparisonTests(unittest.TestCase):
    def test_balanced_schedule_and_small_bookends(self):
        from scripts.recommendation_pilot.evidence_comparison import schedule
        items = list(schedule(6, 2, True))
        self.assertEqual([i for _, i, _ in items], [0] + [1] * 6 + [0])
        orders = [order for _, i, order in items if i == 1]
        self.assertEqual(len(set(orders)), 6)
        for order in orders:
            self.assertEqual(set(order), {'M0', 'P3-1', 'candidate'})

    def test_failed_audit_restores_callbacks(self):
        from scripts.recommendation_pilot.evidence_comparison import audit
        from taiko_bot.portfolio import r3_quality, score_inputs

        def fail():
            score_inputs._decisions()
            raise RuntimeError('expected')

        callbacks = list(gc.callbacks)
        with patch.object(score_inputs, '_decisions', return_value={}), \
                patch.object(r3_quality, 'score_charts', fail):
            with self.assertRaisesRegex(RuntimeError, 'expected'):
                audit(lambda request: r3_quality.score_charts(), {})
        self.assertEqual(gc.callbacks, callbacks)

    def test_audit_preserves_all_evidence_including_unselected_charts(self):
        from scripts.recommendation_pilot.evidence_comparison import audit
        from taiko_bot.portfolio import r3_quality
        rhythm = {'status': 'Unknown'}
        graph = dict(decision=dict(personalRhythm=rhythm), personal_rhythm=rhythm)
        chart = contracts.ChartContext('one', 'f', 'test', 4, 8, 1, {}, graph)
        other = contracts.ChartContext('two', 'g', 'test', 4, 8, 1, {}, {'other': 1})
        output = {'candidatePool': []}

        def run(charts):
            def calculate(_):
                r3_quality.score_charts()
                return output
            snapshot = contracts.PlayerSnapshot('p', 'fp', 'c', 'at', charts, {})
            with patch.object(r3_quality, 'score_charts', return_value=snapshot):
                result = audit(calculate, {})
            self.assertIs(result['original'], output)
            self.assertEqual(result['profile']['sharedRhythm'], 1)
            return result['profile']['evidenceSHA256']

        self.assertNotEqual(run([chart]), run([chart, other]))
