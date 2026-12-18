"""R3 public startup and first-use isolation. No live accounts or PG connections."""
import asyncio
import gzip
from hashlib import sha256
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sakura_taiko_core.parser.v2_dataset import REQUIRED_DATASET_FIELDS
from taiko_bot.portfolio import calculation_worker, catalog_material, policy, worker
from taiko_bot.portfolio.catalog_structure import OFFICIAL, SCHEMA
from taiko_bot.portfolio.monitor import PublicationMonitor
from taiko_bot.portfolio.precompute import PrecomputeQueue
from taiko_bot.portfolio.public_materials import PublicMaterials


def write_index(root, song):
    line = json.dumps(dict(id=f'song:{song}:course:4')).encode() + b'\n'
    header = dict(schema=SCHEMA, official=dict(complete=True, source=OFFICIAL),
                  count=1, algorithm='a', catalogRevision=str(song))
    with gzip.open(root / 'catalog-material.jsonl.gz', 'wb') as stream:
        stream.write(json.dumps(header).encode() + b'\n' + line)
        stream.write(json.dumps(dict(dataHash=sha256(line).hexdigest())).encode() + b'\n')


class PublicStartup(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('TAIKO_DA2_RUN_ID', None)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        (root / 'inputs').mkdir()
        (root / 'inputs/catalog.json').write_text('{}')
        write_index(root, 1)
        self.songs = songs = root / 'songs'
        songs.mkdir()
        for name in ('song_data.json', 'song_data_raw.json', 'rating_structured_with_ids.json',
                     'taiko_goku_onis.json'):
            (songs / name).write_text('[]')
        (songs / 'constants_id_v2.csv').write_text(
            ','.join(REQUIRED_DATASET_FIELDS) + '\n1,x,oni,1000,8,8,8,8,8,8,8,8\n')

    def test_only_da2_r3_schedules_an_account_free_request(self):
        with patch.object(calculation_worker._worker, 'calculate') as submit, \
                patch.object(policy, 'selected', return_value=policy.LEGACY) as selected:
            self.assertFalse(calculation_worker.warm_public(self.root, self.songs))
            selected.assert_not_called()
            os.environ['TAIKO_DA2_RUN_ID'] = 'test'
            self.assertFalse(calculation_worker.warm_public(self.root, self.songs))
            submit.assert_not_called()
            selected.return_value = policy.R3
            with patch('taiko_bot.portfolio.inputs.shelf') as shelf, \
                    patch('taiko_bot.portfolio.sheet_image.warm_templates') as warm:
                calculation_worker.warm_public(self.root, self.songs)
                shelf.assert_called_once_with(self.songs, policy.R3)
                warm.assert_called_once_with()
            submit.assert_called_once_with(dict(root=str(self.root), songs=str(self.songs),
                                                policy=policy.R3, public_only=True), timeout=60)

    def test_first_read_reuses_index_and_public_replacement_invalidates_it(self):
        with PublicMaterials().activate(), patch.object(
                catalog_material, 'read_index', wraps=catalog_material.read_index) as parse:
            self.assertTrue(worker._warm_public(self.root, self.songs))
            catalog_material.load_material(self.root, self.songs, {})
            self.assertEqual(parse.call_count, 1)
            write_index(self.root, 2)
            _, rows, *_ = catalog_material.load_material(self.root, self.songs, {})
            self.assertEqual(list(rows), ['song:2:course:4'])
            self.assertEqual(parse.call_count, 2)

    def test_real_worker_needs_no_player_and_skips_if_already_running(self):
        process = calculation_worker.CalculationWorker()
        self.addCleanup(process.close)
        request = dict(root=str(self.root), songs=str(self.songs), policy=policy.R3, public_only=True)
        self.assertTrue(process.calculate(request, timeout=15))
        first = process.process
        self.assertFalse(process.calculate(request, timeout=15))
        self.assertIs(first, process.process)
        self.assertIsNone(first.poll())


class StartupQueue(unittest.IsolatedAsyncioTestCase):
    async def test_da2_monitor_primes_the_same_worker_without_enrollment(self):
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()

        async def watch(schedule, retry):
            await asyncio.Event().wait()

        def prime(root, songs):
            loop.call_soon_threadsafe(ready.set)
            return True

        control = SimpleNamespace(recommendation=lambda: (policy.R3, 1, 3),
                                  schedule=lambda: (0, 0, 'Asia/Shanghai', 30))
        with patch.dict(os.environ, TAIKO_DA2_RUN_ID='test'), \
                patch.dict(sys.modules, {'da2.control': control, 'da2.score_wakeup': SimpleNamespace(watch=watch)}), \
                patch.object(calculation_worker, 'warm_public', side_effect=prime) as warm:
            monitor = PublicationMonitor('root', 'unused', 'songs')
            try:
                await monitor.start()
                await asyncio.wait_for(ready.wait(), 2)
                warm.assert_called_once_with(Path('root'), Path('songs'))
                self.assertFalse(monitor.queue.pending)
            finally:
                await monitor.close()

    async def test_failed_warmup_does_not_block_loop_or_lose_pending_work(self):
        loop = asyncio.get_running_loop()
        started, done = asyncio.Event(), asyncio.Event()
        release = Event()
        seen = []

        def warm():
            loop.call_soon_threadsafe(started.set)
            release.wait(3)
            raise ValueError('private detail')

        def prepare(player, version):
            seen.append((player, version))
            loop.call_soon_threadsafe(done.set)

        with patch.dict(os.environ, {}, clear=True):
            queue = PrecomputeQueue(prepare)
        queue.delay = 0
        with self.assertLogs('taiko_bot.portfolio.precompute', 'WARNING') as logs:
            queue.start(warmup=warm)
            try:
                await asyncio.wait_for(started.wait(), 2)
                queue.submit('synthetic', (1, 'old'))
                queue.submit('synthetic', (2, 'new'))
                release.set()
                await asyncio.wait_for(done.wait(), 2)
            finally:
                release.set()
                await queue.close()
        self.assertEqual(seen, [('synthetic', (2, 'new'))])
        self.assertNotIn('private detail', str(logs.output))
