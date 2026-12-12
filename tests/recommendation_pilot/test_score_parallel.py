"""Score splits are independent, ordered, and never partially reused after failure."""
import gc
import multiprocessing
import os
import time
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import score_parallel as parallel


class ScoreSplits(unittest.TestCase):
    def test_no_fork_in_bot_or_with_native_threads(self):
        contexts = ['a', 'b']
        with patch.object(parallel, '_parallel', side_effect=AssertionError):
            self.assertEqual(parallel.score_splits(contexts, lambda x: {x: x}), dict(a='a', b='b'))
            with parallel.calculation_process(), patch.object(os, 'listdir', return_value=['1', '2']):
                self.assertFalse(parallel._can_fork())
            self.assertFalse(parallel._can_fork())

    def test_startup_failure_replays_all_and_serial_errors_propagate(self):
        with patch.object(parallel, '_can_fork', return_value=True), \
                patch.object(parallel, 'worker_count', return_value=2), \
                patch.object(parallel, '_parallel', side_effect=OSError('no resources')):
            self.assertEqual(parallel.score_splits(['a', 'b'], lambda x: {x: x}), dict(a='a', b='b'))
            with self.assertRaises(ZeroDivisionError):
                parallel.score_splits(['a', 'b'], lambda x: 1/0)


@unittest.skipUnless(hasattr(os, 'memfd_create'), 'Linux worker')
class SplitProcesses(unittest.TestCase):
    def setUp(self):
        with parallel.calculation_process():
            if not parallel._can_fork():
                self.skipTest('requires a dedicated single-threaded interpreter')
        limit = patch.object(parallel, 'worker_count', return_value=2)
        limit.start()
        self.addCleanup(limit.stop)
        self.children = multiprocessing.active_children()
        self.enabled = gc.isenabled()

    def tearDown(self):
        self.assertEqual(multiprocessing.active_children(), self.children)
        self.assertEqual(gc.get_freeze_count(), 0)
        self.assertEqual(gc.isenabled(), self.enabled)

    def test_worker_limit_and_merge_order(self):
        contexts = ['evaluation', 'train-0', 'train-1', 'train-2']
        for workers in (1, 2, 4):
            with self.subTest(workers=workers), parallel.calculation_process(), \
                    patch.object(parallel, 'worker_count', return_value=workers):
                result = parallel.score_splits(contexts, lambda key: {key: os.getpid()})
                self.assertEqual(list(result), contexts)
                self.assertEqual(len(set(result.values())), workers)
                self.assertEqual(os.getpid() in result.values(), workers == 1)

    def test_order_large_result_and_private_state(self):
        values = []
        def compute(key):
            values.append(key)
            return {key: (os.getpid(), values, b'x' * 2**20)}
        with parallel.calculation_process():
            result = parallel.score_splits(['b', 'a'], compute)
        self.assertEqual(list(result), ['b', 'a'])
        self.assertEqual(values, [])
        self.assertNotEqual(result['b'][0], result['a'][0])
        for key, (pid, history, payload) in result.items():
            self.assertNotEqual(pid, os.getpid())
            self.assertEqual(history, [key])
            self.assertEqual(len(payload), 2**20)

    def test_timeout_and_crash_discard_completed_sibling(self):
        parent = os.getpid()
        for mode in ('hang', 'crash', 'exception'):
            def compute(key):
                if key == 'b' and os.getpid() != parent:
                    if mode == 'hang':
                        time.sleep(10)
                    if mode == 'crash':
                        os._exit(2)
                    raise ValueError('private text')
                return {key: os.getpid()}
            with self.subTest(mode=mode), parallel.calculation_process(), \
                    self.assertLogs(parallel.LOG, level='WARNING') as logs:
                result = parallel.score_splits(['a', 'b'], compute, timeout=.3)
                self.assertEqual(result, dict(a=parent, b=parent))
                self.assertNotIn('private text', str(logs.output))
