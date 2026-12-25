"""Celebrations across processes, crashes and an unavailable ledger. Synthetic accounts only."""
import asyncio
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from weakref import WeakValueDictionary

from experience_r2 import Room
from taiko_bot.makina import service, visits
from taiko_bot.makina.native import NativeReadError

RESULT = '898,800 → 940,000'


class Base:
    def room(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.addCleanup(service._UNSAVED.clear)
        self.w = Room(temp.name)
        return self.w

    def sql(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def intents(self):
        return self.sql('SELECT DISTINCT state FROM makina_send_intent')

    def request(self, key):
        return self.sql('SELECT count(*) FROM makina_visit WHERE request_key=?', key)[0][0]

    @staticmethod
    def other_process():
        """In-process locks and the unsaved receipts are the only things another process cannot see."""
        return patch.multiple(service, _PLAYER_LOCKS=WeakValueDictionary(), _ACTOR_LOCKS=WeakValueDictionary(),
                              _UNSAVED={})


class ProcessTests(Base, unittest.IsolatedAsyncioTestCase):
    async def start(self, receive, key='a'):
        """Return once this reply is on the network."""
        sending = asyncio.Event()
        async def deliver(reply, verify):
            sending.set()
            await receive(reply, verify)
        task = asyncio.create_task(self.w.reply('makina', key=key, receive=deliver))
        await asyncio.wait_for(sending.wait(), 8)
        return task

    async def prepared(self):
        w = self.room()
        await w.reply('makina', key='home')
        w.practice(10, high_score=940000)

    async def test_another_process_waits_and_then_tells_something_else(self):
        await self.prepared()
        w, finish = self.w, asyncio.Event()
        first = await self.start(lambda *_: finish.wait())
        self.assertEqual(self.intents(), [('sending',)])
        with sqlite3.connect(w.path, timeout=.1) as conn:
            conn.execute('BEGIN IMMEDIATE')  # nothing holds a write transaction during the send
            conn.rollback()
        with self.other_process():
            second = asyncio.create_task(w.reply('makina', key='b'))
            await asyncio.sleep(.4)
            self.assertFalse(second.done())
            finish.set()
            told, other = await asyncio.wait_for(asyncio.gather(first, second), 8)
        self.assertIn(RESULT, told.text)
        self.assertIsNone(other.screen.companion.moment)
        self.assertEqual((self.request('a'), self.request('b'), self.intents()), (1, 1, []))
        self.assertEqual(self.sql("SELECT request_key FROM makina_visit_event WHERE event_key LIKE 'gold/%'"), [('a',)])

    async def test_same_request_in_two_processes_is_answered_once(self):
        await self.prepared()
        w, finish = self.w, asyncio.Event()
        first = await self.start(lambda *_: finish.wait())
        with self.other_process():
            second = asyncio.create_task(w.reply('makina', key='a'))
            await asyncio.sleep(.3)
            finish.set()
            told, other = await asyncio.wait_for(asyncio.gather(first, second), 8)
        self.assertIn(RESULT, told.text)
        self.assertIsNone(other)
        self.assertEqual(self.request('a'), 1)

    async def test_failure_elsewhere_hands_the_celebration_to_the_waiting_process(self):
        await self.prepared()
        w, finish = self.w, asyncio.Event()
        async def lost(reply, verify):
            await finish.wait()
            raise TimeoutError
        first = await self.start(lost)
        with self.other_process():
            second = asyncio.create_task(w.reply('makina', key='b'))
            await asyncio.sleep(.3)
            finish.set()
            _, reply = await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True), 8)
        self.assertIn(RESULT, reply.text)
        self.assertEqual((self.request('a'), self.request('b'), self.intents()), (0, 1, []))

    async def test_a_hung_send_delays_another_process_for_one_lease_only(self):
        await self.prepared()
        w, finish = self.w, asyncio.Event()
        with patch.object(visits, 'LEASE', .5):
            first = await self.start(lambda *_: finish.wait())
            with self.other_process():
                # The synthetic wall clock stands still, so only the monotonic limit can end this wait.
                reply = await asyncio.wait_for(w.reply('makina', key='b'), 8)
            self.assertIn(RESULT, reply.text)
            finish.set()
            await first
        self.assertEqual((self.request('a'), self.request('b')), (1, 1))
        self.assertEqual(self.sql("SELECT request_key FROM makina_visit_event WHERE event_key LIKE 'gold/%'"), [('b',)])

    async def test_unknown_outcome_is_kept_as_unknown_and_a_refused_send_leaves_nothing(self):
        await self.prepared()
        w = self.w
        async def lost(reply, verify):
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            await w.reply('makina', key='x', receive=lost)
        self.assertEqual(self.intents(), [('unknown',)])
        async def refused(reply, verify):
            return False
        await service.handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, None, send_rendered=refused,
                                  request_key='y', clock=lambda: w.now)
        self.assertEqual(self.intents(), [])
        self.assertIn(RESULT, (await w.reply('makina', key='z')).text)
        self.assertEqual(self.intents(), [])

    def busy(self, times):
        real, calls = visits.acknowledge, []
        def acknowledge(*args, **options):
            calls.append(args)
            if len(calls) <= times:
                raise sqlite3.OperationalError('database is locked')
            return real(*args, **options)
        return patch.object(visits, 'acknowledge', acknowledge)

    async def test_a_busy_ledger_gets_the_confirmed_receipt_on_the_second_write(self):
        await self.prepared()
        with self.busy(1):
            await self.w.reply('makina', key='a')
        self.assertEqual(self.request('a'), 1)
        self.assertIsNone((await self.w.reply('makina', key='b')).screen.companion.moment)

    async def test_a_receipt_that_could_not_be_saved_is_written_before_the_next_reply(self):
        await self.prepared()
        w, stamp = self.w, self.w.now
        with self.busy(2), self.assertRaises(sqlite3.OperationalError):
            await w.reply('makina', key='a')
        with self.busy(3), self.assertRaises(sqlite3.OperationalError):
            await w.reply('makina 适用目标', key='')
        self.assertEqual((self.request('a'), [len(v) for v in service._UNSAVED.values()]), (0, [2]))
        w.now += 60
        reply = await w.reply('makina', key='b')
        self.assertIsNone(reply.screen.companion.moment)
        self.assertEqual(self.sql("SELECT kind,delivered_at FROM makina_visit WHERE request_key='a'"), [('visit', stamp)])
        self.assertEqual(self.sql("SELECT count(*) FROM makina_visit WHERE kind='unidentified'"), [(1,)])
        self.assertIsNone(await w.reply('makina', key='a'))
        self.assertEqual((self.intents(), service._UNSAVED), ([], {}))

    async def test_a_saved_receipt_never_crosses_a_rebinding(self):
        await self.prepared()
        w = self.w
        with self.busy(2), self.assertRaises(sqlite3.OperationalError):
            await w.reply('makina', key='a')
        original = w.fx.state.records
        w.fx.state.records = [(9, *original[0][1:])]
        with w.fx.reader.grant(w.fx.actor) as grant:
            self.assertNotEqual(grant.binding_observation, service._UNSAVED[str(w.path), w.fx.player][0][0])
        await w.reply('makina', key='b')
        self.assertEqual((self.request('a'), self.request('b'), len(service._UNSAVED)), (0, 1, 1))
        w.fx.state.records = original
        self.assertIsNone((await w.reply('makina', key='c')).screen.companion.moment)
        self.assertEqual((self.request('a'), service._UNSAVED), (1, {}))

    async def test_revoked_after_sending_is_not_remembered(self):
        await self.prepared()
        async def revoked(reply, verify):
            self.w.fx.state.virtual = True
        with self.assertRaises(NativeReadError):
            await self.w.reply('makina', key='a', receive=revoked)
        self.assertEqual((service._UNSAVED, self.intents()), ({}, [('unknown',)]))

    async def test_an_ordinary_visit_reserves_nothing(self):
        await self.prepared()
        await self.w.reply('makina', key='a')
        with patch.object(visits, 'claim', side_effect=AssertionError('extra write')):
            self.assertIsNone((await self.w.reply('makina', key='b')).screen.companion.moment)
            await self.w.reply('makina 适用目标', key='c')

    def test_unsaved_receipts_are_bounded(self):
        self.addCleanup(service._UNSAVED.clear)
        for player in range(service._UNSAVED_PLAYERS + 5):
            for number in range(service._UNSAVED_REPLIES + 3):
                service._remember(player, number)
        self.assertEqual(len(service._UNSAVED), service._UNSAVED_PLAYERS)
        self.assertEqual({len(items) for items in service._UNSAVED.values()}, {service._UNSAVED_REPLIES})


class CrashTests(Base, unittest.TestCase):
    def test_killed_between_platform_confirmation_and_commit(self):
        w = self.room()
        asyncio.run(w.reply('makina', key='home'))
        w.practice(10, high_score=940000)
        pid = os.fork()
        if not pid:
            async def die(reply, verify):
                os._exit(17 if RESULT in reply.text else 1)
            try:
                asyncio.run(w.reply('makina', key='a', receive=die))
            finally:
                os._exit(2)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 17)
        self.assertEqual((self.intents(), self.request('a')), ([('sending',)], 0))
        rewards = self.sql('SELECT * FROM reward ORDER BY id')
        # The platform had it, the ledger cannot know. The event is told again, its rewards are not paid again.
        w.now += visits.LEASE + 1
        self.assertIn(RESULT, asyncio.run(w.reply('makina', key='a')).text)
        self.assertEqual((self.intents(), self.request('a')), ([], 1))
        self.assertEqual(self.sql('SELECT * FROM reward ORDER BY id'), rewards)
        self.assertIsNone(asyncio.run(w.reply('makina', key='b')).screen.companion.moment)


if __name__ == '__main__':
    unittest.main()
