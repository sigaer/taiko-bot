"""Async back-pressure precedes opening a shared source or claiming a delivery."""
import asyncio
from contextlib import contextmanager
import os
import sys
from threading import Event, get_ident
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

    def test_redelivery_during_a_slow_send_cannot_trigger_a_second_busy_reply(self):
        async def exercise():
            started, release = asyncio.Event(), asyncio.Event()
            attempts = []

            async def request(actor, *_):
                attempts.append(actor)
                started.set()
                await release.wait()
                return True

            async def ask(actor, key):
                return await service.handle_text(actor, 'makina', None, None, None, request_key=key)

            with patch.object(service, '_authorized_text', request), patch.object(service.visits, 'LEASE', .02):
                original = asyncio.create_task(ask(1, 'same'))
                await started.wait()
                try:
                    self.assertTrue(await ask(1, 'same'))
                    with self.assertRaises(TimeoutError):
                        await ask(1, 'another')
                    self.assertEqual(attempts, [1])
                finally:
                    release.set()
                    await original
                # Only the durable receipt can decide a subsequent retry.
                self.assertTrue(await ask(1, 'same'))
                self.assertEqual(attempts, [1, 1])

        asyncio.run(exercise())

    def test_repeated_cancellation_waits_for_the_actual_grant_worker(self):
        started, resume = Event(), Event()
        issued = []

        @contextmanager
        def grant(actor, *, delivery):
            self.assertTrue(delivery)
            started.set()
            self.assertTrue(resume.wait(3))
            issued.append(actor)
            try:
                yield object()
            finally:
                issued.append('closed')

        async def exercise():
            reader = SimpleNamespace(grant=grant)
            call = asyncio.create_task(service.handle_text('actor', 'makina', reader, None, None))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                for _ in range(2):
                    call.cancel()
                    await asyncio.sleep(.02)
                self.assertFalse(call.done())
            finally:
                resume.set()
                with self.assertRaises(asyncio.CancelledError):
                    await call

        asyncio.run(exercise())
        self.assertEqual(issued, ['actor', 'closed'])

    def test_no_pg_queue_on_sqlite_or_worker(self):
        async def exercise():
            async with request_slots.admission(asyncio.Lock(), wait=0):
                self.assertFalse(request_slots._queues)

        for mode, role in [('', ''), ('production', 'worker')]:
            with patch.dict(os.environ, TAIKO_DA2_MODE=mode, TAIKO_DA2_SERVICE=role):
                asyncio.run(exercise())


class BotFailure(unittest.TestCase):
    def test_cancel_during_failed_binding_does_not_trigger_a_late_error_reply(self):
        from tempfile import TemporaryDirectory
        from experience import World
        from test_r2c_transport_audit import InProcessBot, _event, _OfficialBot, _onebot, _registered

        def failed(actor):
            started.set()
            self.assertTrue(resume.wait(4))
            raise error

        async def exercise():
            call = asyncio.create_task(dispatch(bot, event))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                call.cancel()
                await asyncio.sleep(.02)
            finally:
                resume.set()
            result, = await asyncio.gather(call, return_exceptions=True)
            self.assertEqual(bot.sent, [])
            self.assertIsInstance(result, asyncio.CancelledError)

        with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = World(root, empty=True)
            with _registered(w) as dispatch, patch.object(w.fx.provider, 'native_binding', failed):
                for bot, event, error in (
                        (InProcessBot(), _onebot(w, 'makina'), OSError('synthetic binding error')),
                        (_OfficialBot(), _event('group'), service.NativeReadError('changed'))):
                    started, resume = Event(), Event()
                    asyncio.run(exercise())
            with w.engine.ledger.transaction() as tx:
                self.assertEqual(tx.execute('SELECT count(*) FROM makina_refused').fetchone()[0], 1)

    def test_public_help_does_not_need_a_provider_or_rules_on_either_adapter(self):
        from tempfile import TemporaryDirectory
        from experience import World
        from test_r2c_transport_audit import InProcessBot, _event, _OfficialBot, _onebot, _registered
        from taiko_bot.runtime.player import makina

        with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = World(root, empty=True)
            one, qq = InProcessBot(), _OfficialBot()
            with _registered(w) as dispatch, patch.object(makina, 'NativeReader') as reader, patch.object(
                    makina, 'GrowthEngine', side_effect=OSError('unavailable')) as engine:
                asyncio.run(dispatch(one, _onebot(w, 'makina 帮助')))
                asyncio.run(dispatch(qq, _event('group', text='makina 用法')))
                reader.assert_not_called()
                engine.assert_not_called()
            self.assertEqual(len(one.sent), 1)
            self.assertEqual(len(qq.sent), 1)
            for sent in (one.sent, qq.sent):
                self.assertIn(makina.copy.HELP.splitlines()[0], str(sent[0]))
            self.assertFalse(qq.uploads)

    def test_registered_rule_reader_runs_in_worker_after_dedup_and_drains_on_cancel(self):
        from tempfile import TemporaryDirectory
        from experience import World
        from test_r2c_transport_audit import InProcessBot, _onebot, _registered
        from taiko_bot.runtime.player import makina

        loop_thread = get_ident()

        def slow_rules(path):
            threads.append(get_ident())
            started.set()
            if threads[-1] != loop_thread:
                self.assertTrue(release.wait(5))
            return w.engine

        async def exercise(cancel):
            bot = InProcessBot()
            event = _onebot(w, 'makina')
            request = asyncio.create_task(dispatch(bot, event))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                self.assertNotIn(loop_thread, threads)
                await asyncio.wait_for(dispatch(bot, event), 2)
                self.assertEqual(bot.sent, [])
                await asyncio.wait_for(dispatch(bot, _onebot(w, 'makina 帮助', key=8)), 2)
                self.assertEqual(len(threads), 1)
                self.assertEqual(len(bot.sent), 1)
                self.assertIn(makina.copy.HELP.splitlines()[0], bot.sent[0])
                binding.assert_not_called()
                if cancel:
                    for _ in range(2):
                        request.cancel()
                        await asyncio.sleep(.02)
                    self.assertFalse(request.done())
            finally:
                release.set()
                result, = await asyncio.gather(request, return_exceptions=True)
            if cancel:
                self.assertIsInstance(result, asyncio.CancelledError)
                binding.assert_not_called()
                self.assertEqual(len(bot.sent), 1)
            else:
                self.assertIsNone(result)
                self.assertTrue(binding.called)
                self.assertEqual(len(bot.sent), 2)
                self.assertIn('[CQ:image', bot.sent[1])

        with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = World(root, empty=True)
            access = SimpleNamespace(BUDGET={'bot': (16, ())})
            with _registered(w) as dispatch, patch.object(request_slots, 'pooled_bot', return_value=True), \
                    patch.dict(sys.modules, {'da2.ops.access': access}), \
                    patch.object(makina, 'GrowthEngine', slow_rules), \
                    patch.object(w.fx.provider, 'native_binding', wraps=w.fx.provider.native_binding) as binding:
                for cancel in (True, False):
                    started, release, threads = Event(), Event(), []
                    asyncio.run(exercise(cancel))
                    self.assertFalse(request_slots._queues)

    def test_rule_read_failure_before_a_grant_only_sends_a_public_text_reply(self):
        from tempfile import TemporaryDirectory
        from experience import World
        from test_r2c_transport_audit import InProcessBot, _event, _OfficialBot, _onebot, _registered
        from taiko_bot.runtime.player import makina

        private = 'synthetic-database-details'
        with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = World(root, empty=True)
            one, qq = InProcessBot(), _OfficialBot()
            with _registered(w) as dispatch, patch.object(
                    makina, 'GrowthEngine', side_effect=RuntimeError(private)), patch.object(
                    makina.logger, 'warning') as warning:
                asyncio.run(dispatch(one, _onebot(w, 'makina')))
                asyncio.run(dispatch(qq, _event('group')))
                self.assertEqual(warning.call_count, 2)
                self.assertNotIn(private, repr(warning.call_args_list))

            message = makina.copy.feedback(makina.ReasonCode.TEMPORARILY_UNAVAILABLE)
            self.assertEqual(one.sent, [message])
            self.assertEqual(len(qq.sent), 1)
            self.assertIn(message, str(qq.sent[0]))
            self.assertNotIn(private, str(qq.sent))
            self.assertFalse(qq.uploads)
