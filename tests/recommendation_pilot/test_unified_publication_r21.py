import asyncio
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from taiko_bot.portfolio.publications import catch_up, _pending, prepare_latest
from taiko_bot.portfolio.service import query
from taiko_bot.portfolio.batch import BatchStore
from taiko_store.publication import PublicationError, PublicationStore
from test_batch_r21 import material, score


class LivePublication(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.root, self.songs = base/'state', base/'songs'
        self.songs.mkdir()
        catalog = [dict(id=i, shelf_status=0, level_4=9) for i in range(1,53)]
        for name in ('song_data.json','song_data_raw.json'):
            (self.songs/name).write_text(json.dumps(catalog))
        self.native = PublicationStore(base/'userdata','7')
        self.store = BatchStore(self.root,'7')

    def publish(self, value):
        with self.native.exclusive():
            self.native.adopt()
            self.native.commit({'current': json.dumps(score(value)).encode()})
            return self.native.reader().publication

    def test_retained_generations_settle_once_and_visitors_are_read_only(self):
        from taiko_bot.portfolio.acceptance import digest
        with patch('taiko_bot.portfolio.service.calculate',return_value=material()) as build:
            pub = self.publish(900000)
            batch = query(self.root,'7',pub,score(900000),self.songs,100)
            val = self.store.current_display(pub['commitId'],digest(score(900000)),{'song:1:course:4'})
            self.assertEqual(val.action_ids, ('pb-1',))
            self.assertEqual(self.store.events(),[])
            self.store.deliver(batch['batchId'],['pb-1'])
            self.publish(955000)
            last = self.publish(960000)
            for _ in range(2):
                catch_up(self.root,self.native.root,self.songs,'7')
            self.assertEqual(self.store.cursor(),(last['sequence'],last['commitId']))
            self.assertEqual(build.call_count, 1)
            self.assertEqual(sum(e['eventType']=='GoalAchieved' for e in self.store.events()),1)
            self.assertIsNone(self.store.current_display(pub['commitId'],digest(score(900000)),set()))
            with self.native.shared(), self.assertRaises(PublicationError):
                _pending(self.native,(last['sequence']-1,'a'*32))

    def test_r3_background_pool_is_reused_without_replacing_acknowledged_sheet(self):
        from taiko_bot.portfolio import policy, service
        with patch.object(policy, 'selected', return_value=policy.R3), \
                patch.object(policy, 'material_key', return_value='fixed-inputs'), \
                patch.object(service, 'calculate', return_value=dict(material(), policyVersion=policy.R3)) as build:
            first = query(self.root, '7', self.publish(900000), score(900000), self.songs, 100)
            ids = [a['actionId'] for a in first['displayActions']]
            self.store.deliver(first['batchId'], ids, record_sheet=True)
            original = self.store.held_sheet()
            publication = self.publish(960000)
            version = catch_up(self.root, self.native.root, self.songs, '7')
            self.assertEqual(build.call_count, 1)
            self.assertTrue(prepare_latest(self.root, self.native.root, self.songs, '7', version))
            self.assertEqual(build.call_count, 2)
            self.assertEqual(self.store.held_sheet(), original)
            settled = self.store.events(first['batchId'])
            self.assertEqual([e['actionId'] for e in settled if e['eventType']=='GoalAchieved'], ['pb-1'])
            build.side_effect = AssertionError('rotation rebuilt prepared material')
            rotated = query(self.root, '7', publication, score(960000), self.songs, 100, 'rotate',
                            previous_families={a['family'] for a in original['displayActions']})
            self.assertNotEqual(rotated['batchId'], first['batchId'])
            self.assertEqual(self.store.held_sheet(), original)
            self.assertEqual(self.store.events(first['batchId']), settled)
            self.store.deliver(rotated['batchId'], [a['actionId'] for a in rotated['displayActions']],
                               record_sheet=True)
            self.assertEqual(self.store.held_sheet()['batchId'], rotated['batchId'])

    def test_gap_keeps_observed_achievement_and_marks_attempts_unknown(self):
        b = self.store.query('a','1',score(900000),material,sequence=8)
        self.store.deliver(b['batchId'],['pb-1'])
        self.store.query('c','3',score(960000),material,sequence=10)
        achievement, = [e for e in self.store.events() if e['eventType']=='GoalAchieved']
        self.assertEqual(achievement['payload']['missingPublications'],1)
        self.assertIsNone(achievement['payload']['sourceIntervalAttempts'])

    async def test_native_monitor_catches_external_commit_and_restart(self):
        from taiko_bot.portfolio.monitor import PublicationMonitor
        watch = PublicationMonitor(self.root, self.native.root, self.songs)

        async def caught_up(publication):
            async with asyncio.timeout(5):
                while self.store.cursor() != (publication['sequence'], publication['commitId']):
                    await asyncio.sleep(.01)

        with patch('taiko_bot.portfolio.service.calculate', return_value=material()) as build:
            pub = self.publish(900000)
            batch = query(self.root, '7', pub, score(900000), self.songs, 100)
            first = [a['actionId'] for a in batch['displayActions']]
            self.store.deliver(batch['batchId'], first)
            rotated = query(self.root, '7', pub, score(900000), self.songs, 100, 'rotate')
            second = [a['actionId'] for a in rotated['displayActions']]
            self.store.deliver(batch['batchId'], second)
            displayed = set(first + second)
            self.assertEqual(len(displayed), 32)
            await watch.start()
            try:
                await caught_up(self.publish(955000))
            finally:
                await watch.close()
            self.assertEqual(build.call_count, 1)
            watch.queue.delay = .05
            newer = self.publish(960000)
            await watch.start()
            try:
                await caught_up(newer)
                async with asyncio.timeout(5):
                    while True:
                        with sqlite3.connect(self.store.path) as db:
                            if db.execute('SELECT 1 FROM prepared_pool').fetchone():
                                break
                        await asyncio.sleep(.01)
            finally:
                await watch.close()
            self.assertEqual(build.call_count, 2)
            events = self.store.events(batch['batchId'])
            self.assertEqual([e['actionId'] for e in events if e['eventType'] == 'GoalAchieved'], ['pb-1'])
            self.assertCountEqual([e['actionId'] for e in events
                                   if e['eventType'] in ('GoalAchieved', 'GoalSuperseded')], displayed)
