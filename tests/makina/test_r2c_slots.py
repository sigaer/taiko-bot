"""Async back-pressure precedes opening a shared source or claiming a delivery."""
import asyncio
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.makina import request_slots, service


class RequestSlots(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TAIKO_DA2_MODE='acceptance', TAIKO_DA2_SERVICE='bot'))
        # This suite also runs without the optional PostgreSQL driver.
        self.enterContext(patch.dict(sys.modules, {'da2.ops.access': SimpleNamespace(BUDGET={'bot': (16, ())})}))

    def test_bounded_queue_and_cancelled_sends_across_successive_event_loops(self):
        async def exercise():
            started, release = [], asyncio.Event()

            async def request(actor, *_):
                started.append(actor)
                await release.wait()
                return True

            async def handle(actor):
                return await service.handle_text(actor, 'makina', None, None, None)

            with patch.object(service, '_authorized_text', request):
                tasks = [asyncio.create_task(handle(i)) for i in range(16)]
                await asyncio.sleep(0)
                self.assertEqual(started, [0, 1, 2])
                with self.assertRaises(TimeoutError):
                    await handle(16)
                # Help has no account or database dependency.
                seen = []

                async def send(text, verify, **_):
                    seen.append(verify)

                self.assertTrue(await service.handle_text(16, 'makina 帮助', None, None, send))
                self.assertEqual(seen, [None])
                for i in (3, 0):  # waiting for a slot, then inside the send
                    tasks[i].cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await tasks[i]
                release.set()
                results = await asyncio.gather(*tasks, handle(0), handle(3), return_exceptions=True)
                self.assertEqual(results.count(True), 16)
                self.assertEqual(sorted(started), sorted([*range(16), 0]))

        for _ in range(2):
            asyncio.run(exercise())
            self.assertFalse(request_slots._queues)

    def test_waiting_twice_for_one_actor_does_not_reserve_a_slot_or_open_another_grant(self):
        async def exercise():
            seen, release = [], asyncio.Event()

            async def request(actor, *_):
                seen.append(actor)
                await release.wait()
                return True

            with patch.object(service, '_authorized_text', request):
                tasks = [asyncio.create_task(service.handle_text(i, 'makina', None, None, None))
                         for i in [0, 0, 0, 1, 2]]
                await asyncio.sleep(0)
                self.assertEqual(seen, [0, 1, 2])
                actor = asyncio.Lock()
                for lock in (service._ACTOR_LOCKS[0], actor):
                    with self.assertRaises(TimeoutError):
                        async with request_slots.admission(lock, wait=.01):
                            self.fail('timeout opened a grant')
                self.assertFalse(actor.locked())
                release.set()
                self.assertTrue(all(await asyncio.gather(*tasks)))
                self.assertEqual(seen, [0, 1, 2, 0, 0])

        asyncio.run(exercise())

    def test_no_pg_queue_on_sqlite_or_worker(self):
        async def exercise():
            async with request_slots.admission(asyncio.Lock(), wait=0):
                self.assertFalse(request_slots._queues)

        for mode, role in [('', ''), ('production', 'worker')]:
            with patch.dict(os.environ, TAIKO_DA2_MODE=mode, TAIKO_DA2_SERVICE=role):
                asyncio.run(exercise())
