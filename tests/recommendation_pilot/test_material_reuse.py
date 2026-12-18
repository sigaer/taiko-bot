"""Public invalidation, request ownership and exact V2 training-pool equivalence."""
from copy import deepcopy
from dataclasses import replace
import io
import gzip
import json
import os
import select
import signal
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import catalog_material, generator, public_materials, worker
from taiko_bot.portfolio.calculation_worker import CalculationError, CalculationWorker
from taiko_bot.portfolio.contracts import ChartContext, freeze, plain
from taiko_bot.recommendation_pilot.prediction_r19 import GroupedV2Session
from taiko_bot.recommendation_pilot.v2_prediction_r18 import V2PBSession
from test_v2_prediction_r18 import fixture, prediction


class PublicReuse(unittest.TestCase):
    def test_pg_rhythm_reuses_only_the_current_public_revision(self):
        from da2 import compute
        with public_materials.PublicMaterials().activate(), patch('da2.catalog.run_id', return_value='run'), \
                patch('da2.runtime.run_id', return_value='run'), patch('da2.catalog.enabled', return_value=False), \
                patch.object(compute, 'stamp', return_value=('run', 'rhythm', 'a')) as stamp, \
                patch.object(compute, 'document', side_effect=[{'v': 1}, {'v': 2}]) as read:
            path = Path('/public/rhythm.json')
            first = public_materials.read_json(path)
            self.assertIs(public_materials.read_json(path), first)
            stamp.return_value = ('run', 'rhythm', 'b')
            self.assertEqual(public_materials.read_json(path), {'v': 2})
            self.assertEqual(read.call_count, 2)

    def test_same_content_atomic_and_gzip_header_rewrites_reuse_parsed_material(self):
        with TemporaryDirectory() as directory, public_materials.PublicMaterials().activate():
            path = Path(directory)/'catalog.json'
            path.write_text('{}')
            before = public_materials.read_json(path)
            replacement = path.with_suffix('.new'); replacement.write_text('{}')
            os.replace(replacement, path)
            self.assertIs(public_materials.read_json(path), before)
            compressed = Path(directory)/'index.gz'
            calls = []
            def reader():
                calls.append(True)
                with gzip.open(compressed) as stream:
                    return [stream.read()]
            for timestamp in (1, 2):
                with compressed.open('wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=timestamp) as stream:
                    stream.write(b'index')
                self.assertEqual(public_materials.load('structure', (compressed,), reader), [b'index'])
            self.assertEqual(len(calls), 1)

    def test_atomic_replacement_deletion_and_failed_reads_do_not_serve_stale_data(self):
        with TemporaryDirectory() as directory, public_materials.PublicMaterials().activate():
            path = Path(directory) / 'catalog.json'
            path.write_text('{"version":1}')
            first = public_materials.read_json(path)
            self.assertIs(public_materials.read_json(path), first)
            replacement = path.with_suffix('.new')
            replacement.write_text('{"version":2}')
            os.utime(replacement, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
            os.replace(replacement, path)
            self.assertEqual(public_materials.read_json(path), {'version': 2})
            path.write_text('broken')
            with self.assertRaises(ValueError):
                public_materials.read_json(path)
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                public_materials.read_json(path)
            path.write_text('{"version":3}')
            self.assertEqual(public_materials.read_json(path), {'version': 3})

    def test_mid_read_replacement_is_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'catalog.json'
            path.write_text('old')
            def reader():
                path.write_text('newer')
                return 'old'
            with self.assertRaises(ValueError):
                public_materials.PublicMaterials().load('synthetic', (path,), reader)

    def test_projection_does_not_strip_borrowed_structure_branches(self):
        original = {'song:1:course:4': dict(song=1, course=4, title='T', stars=8,
            notes=100, routes={'M': {}}, timing={'allTimingTransitions': [1],
                                              'transitionPositions': [2], 'whole': {}})}
        original['song:2:course:4'] = dict(song=2, course=4, title='Unmeasured', stars=8, notes=100)
        before = deepcopy(original)
        def projection(*args, **kwargs):
            return {key: dict(row) for key, row in original.items()}
        with patch.object(generator, 'current_structures', projection), patch(
                'taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter.identity_inputs',
                return_value=({}, [])):
            result = generator._charts(original, Path('/synthetic'), {})[0]
        self.assertEqual(original, before)
        self.assertNotIn('routes', result['song:1:course:4'])
        self.assertEqual(result['song:1:course:4']['timing'], {'whole': {}})
        self.assertNotIn('timing', result['song:2:course:4'])

    def test_warm_index_still_falls_back_when_live_copy_becomes_corrupt(self):
        with TemporaryDirectory() as directory, public_materials.PublicMaterials().activate():
            root = Path(directory)
            live, seed = root/'catalog-material.jsonl.gz', root/'seed.gz'
            live.write_text('valid'); seed.write_text('seed')
            def read_index(path):
                if Path(path).read_text() == 'broken':
                    raise ValueError('incomplete')
                return dict(official=dict(complete=True, source=catalog_material.OFFICIAL)), {str(path): {}}
            with patch.object(catalog_material, 'read_index', read_index):
                self.assertEqual(set(catalog_material.load_material(root, root, {'structureIndex': str(seed)})[1]),
                                 {str(live)})
                live.write_text('broken')
                self.assertEqual(set(catalog_material.load_material(root, root, {'structureIndex': str(seed)})[1]),
                                 {str(seed)})


class FrozenEvidence(unittest.TestCase):
    def test_replacement_reuses_owned_frozen_branches_and_detaches_external_proxies(self):
        raw = {'x': [{'y': 1}]}
        proxy = MappingProxyType(raw)
        chart = ChartContext('c', 'f', 'T', 4, 8, 1, proxy, {'large': raw})
        frozen = freeze(chart.evidence)
        self.assertIs(frozen, chart.evidence)
        updated = replace(chart, current_pb=2)
        self.assertIs(updated.record, chart.record)
        self.assertIs(updated.evidence, chart.evidence)
        raw['x'][0]['y'] = 9
        self.assertEqual(plain(updated.record), {'x': [{'y': 1}]})
        self.assertEqual(str(updated.record), str(freeze({'x': [{'y': 1}]})))
        self.assertEqual(updated.record.copy(), {'x': (freeze({'y': 1}),)})
        with self.assertRaises(TypeError):
            updated.record['x'][0]['y'] = 7
        # New evidence still owns all mutable incoming branches.
        other = replace(chart, evidence={'large': chart.evidence['large'], 'fresh': raw})
        self.assertIs(other.evidence['large'], chart.evidence['large'])
        raw['x'].clear()
        self.assertEqual(plain(other.evidence['fresh']), {'x': [{'y': 9}]})


class V2PoolReuse(unittest.TestCase):
    def test_exact_predictions_with_aliases_courses_split_changes_and_mutated_explanations(self):
        rows, options = fixture()
        options['default_ids'] = {2: 1, 3: 1}
        # Include another course so it can never borrow Oni's scales or peers.
        for row in deepcopy(rows[:30]):
            row['level'] = 5
            row['canonicalChartId'] = row['canonicalChartId'].replace(':4', ':5')
            rows.append(row)
            key = row['song_id'], 5
            options['dataset'].song_map[key] = replace(options['dataset'].song_map[(key[0], 4)], level=5)
            options['metadata'][key] = dict(options['metadata'][(key[0], 4)])
            options['ceilings'][key] = 1000000
        cached, reference = GroupedV2Session(rows, **options), GroupedV2Session(rows, **options)
        reference._training_pool = lambda target: V2PBSession._training_pool(reference, target)
        reference._neighbors = lambda *args: V2PBSession._neighbors(reference, *args)
        for families in ({'song:'+str(i) for i in range(1, 70)},
                         {'song:'+str(i) for i in range(25, 81)}, set()):
            cached.restrict(families); reference.restrict(families)
            for row in rows:
                chart = row['canonicalChartId']
                expected = prediction(reference, chart)
                actual = prediction(cached, chart)
                self.assertEqual(actual, expected)
                if 'provenance' in actual:
                    actual['provenance']['scaleIQR'].clear()
                    self.assertEqual(prediction(cached, chart), expected)


STUB = '''import json,os,sys,time
from pathlib import Path
for line in sys.stdin:
 request=json.loads(line)
 if request.get('mode')=='hang': time.sleep(60)
 if request.get('mode')=='exit': os._exit(1)
 if request.get('mode')=='mutate': (Path(request['songs'])/'song_data.json').write_text('[]')
 if request.get('mode')=='error':
  print(json.dumps(dict(ok=False,error='ValueError')),flush=True)
  continue
 print(json.dumps(dict(ok=True,material=dict(player=request['player'],pid=os.getpid()))),flush=True)
'''


class StubWorker(CalculationWorker):
    def command(self):
        return [sys.executable, '-I', '-B', '-u', '-c', STUB]


class WorkerLifecycle(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(); self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root/'inputs').mkdir(); (self.root/'songs').mkdir()
        (self.root/'inputs/catalog.json').write_text('{}')
        self.worker = StubWorker(); self.addCleanup(self.worker.close)

    def request(self, player='A', **kwargs):
        return dict(root=str(self.root), songs=str(self.root/'songs'), player=player, **kwargs)

    def test_reuses_interpreter_and_restarts_after_public_replacement_and_root_change(self):
        first = self.worker.calculate(self.request())
        second = self.worker.calculate(self.request('B'))
        third = self.worker.calculate(self.request())
        self.assertEqual((first['player'], second['player'], third['player']), ('A', 'B', 'A'))
        self.assertEqual(first['pid'], third['pid']); self.assertEqual(first['pid'], second['pid'])
        (self.root/'songs/song_data.json').write_text('[]')
        changed = self.worker.calculate(self.request())
        self.assertNotEqual(first['pid'], changed['pid'])
        replacement = self.root/'songs/replacement.json'
        replacement.write_text('[]')
        os.replace(replacement, self.root/'songs/song_data.json')
        self.assertEqual(self.worker.calculate(self.request())['pid'], changed['pid'])
        (self.root/'songs2').mkdir()
        changed_root = self.worker.calculate(dict(self.request(), songs=str(self.root/'songs2')))
        self.assertNotEqual(changed['pid'], changed_root['pid'])

    def test_crash_error_and_timeout_discard_worker_and_next_request_recovers(self):
        for mode, expected in [('exit', CalculationError), ('error', CalculationError),
                               ('hang', subprocess.TimeoutExpired)]:
            with self.subTest(mode=mode):
                with self.assertRaises(expected):
                    self.worker.calculate(self.request(mode=mode), timeout=.1)
                self.assertIsNone(self.worker.process)
                self.assertEqual(self.worker.calculate(self.request())['player'], 'A')

    @unittest.skipUnless(hasattr(os, 'fork'), 'POSIX process groups')
    def test_close_reaps_group_after_leader_already_exited(self):
        # Only the surviving child keeps the write end of stdout open.
        code = "import os,time; pid=os.fork(); os._exit(2) if pid else time.sleep(10)"
        with patch.object(self.worker, 'command', return_value=[sys.executable, '-c', code]):
            self.worker._start(None)
        process = self.worker.process
        with os.fdopen(os.dup(process.stdout.fileno()), 'rb') as reader:
            try:
                self.assertEqual(process.wait(timeout=3), 2)
                self.assertFalse(select.select([reader], [], [], 0)[0])
                self.worker.close()
                self.assertTrue(select.select([reader], [], [], 2)[0])
                self.assertEqual(reader.read(1), b'')
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    @unittest.skipUnless(hasattr(os, 'fork'), 'POSIX process groups')
    def test_early_exit_with_inherited_stdout_does_not_wait_for_timeout(self):
        code = ("import sys,os,time; sys.stdin.readline(); "
                "pid=os.fork(); os._exit(2) if pid else time.sleep(10)")
        with patch.object(self.worker, 'command', return_value=[sys.executable, '-c', code]):
            with self.assertRaises(CalculationError):
                self.worker.calculate(self.request(), timeout=3)
        self.assertIsNone(self.worker.process)

    @unittest.skipUnless(hasattr(os, 'killpg'), 'POSIX process groups')
    def test_timeout_cancels_the_isolated_process_group(self):
        self.worker.calculate(self.request())
        pid = self.worker.process.pid
        self.assertEqual(os.getpgid(pid), pid)
        with patch.object(os, 'killpg', wraps=os.killpg) as kill_group:
            with self.assertRaises(subprocess.TimeoutExpired):
                self.worker.calculate(self.request(mode='hang'), timeout=.1)
            kill_group.assert_called_once_with(pid, signal.SIGKILL)
        self.assertIsNone(self.worker.process)

    def test_timeout_also_covers_a_worker_that_does_not_read_input(self):
        with patch.object(self.worker, 'command', return_value=[sys.executable, '-c', 'import time;time.sleep(60)']):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.worker.calculate(dict(self.request(), large='x' * (1 << 20)), timeout=.1)
        self.assertIsNone(self.worker.process)

    def test_public_change_during_calculation_discards_result_and_worker(self):
        with self.assertRaises(CalculationError):
            self.worker.calculate(self.request(mode='mutate'))
        self.assertIsNone(self.worker.process)
        self.assertEqual(self.worker.calculate(self.request())['player'], 'A')


class WorkerProtocol(unittest.TestCase):
    def test_only_public_material_is_reused_between_requests(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'public.json'
            path.write_text('{}')
            borrowed = []
            def execute(request):
                borrowed.append(public_materials.read_json(path))
                return {'player': request['player']}
            source = io.StringIO(''.join(json.dumps(dict(player=player))+'\n' for player in ('A', 'B', 'A')))
            output = io.StringIO()
            with patch.object(sys, 'argv', ['worker', '--serve']), patch.object(sys, 'stdin', source), \
                    patch.object(sys, 'stdout', output), patch.object(worker, 'execute', execute):
                worker.main()
            self.assertTrue(all(item is borrowed[0] for item in borrowed))
            self.assertEqual([json.loads(line)['material']['player'] for line in output.getvalue().splitlines()],
                             ['A', 'B', 'A'])
            self.assertIsNone(public_materials._active.get())

    def test_error_stops_protocol_without_exporting_private_exception_text(self):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['worker', '--serve']), \
                patch.object(sys, 'stdin', io.StringIO('{}\n{}\n')), \
                patch.object(sys, 'stdout', output), patch.object(sys, 'stderr', errors), \
                patch.object(worker, 'execute', side_effect=ValueError('private-player-value')) as execute:
            worker.main()
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(json.loads(output.getvalue()), {'ok': False, 'error': 'ValueError'})
        self.assertNotIn('private-player-value', output.getvalue()+errors.getvalue())


if __name__ == '__main__':
    unittest.main()
