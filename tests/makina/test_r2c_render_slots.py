"""Exercise the Bot's shared image budget without opening a network transport."""
import asyncio
from contextvars import ContextVar
from threading import Event, get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.makina.native import NativeReadError
from taiko_bot.runtime.player import makina, render_executor
from taiko_bot.runtime.request_timing import RequestTrace, phase


class PictureQueue(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pool = render_executor.RenderExecutor(2)
        self.addAsyncCleanup(self.pool.shutdown)
        self.enterContext(patch.object(render_executor, 'executor', self.pool))
        self.enterContext(patch.object(makina, 'pooled_bot', return_value=True))
        self.trace = RequestTrace(platform='onebot_v11', profile='center')
        self.host = get_ident()
        self.sent = []
        self.valid = True
        self.text = '今天先练这一首吧。'

    async def deliver(self):
        async def send(value):
            self.sent.append(value)

        async def finish(matcher, event, value, **_):
            await matcher.send(value)

        def verify():
            self.assertEqual(get_ident(), self.host)
            if not self.valid:
                raise NativeReadError('changed')

        helpers = SimpleNamespace(_finish_image_reply=finish, _finish_text_reply=finish)
        with self.trace.activate():
            return await makina.send_verified(helpers, SimpleNamespace(send=send), SimpleNamespace(),
                                               self.text, verify, image=True, trace=self.trace)

    async def test_render_inherits_numeric_timings_but_no_event_context(self):
        marker = ContextVar('private_event', default=None)
        marker.set('not forwarded')

        def draw(*_):
            with phase('render.fixture'):
                self.assertIsNone(marker.get())
                self.assertNotEqual(get_ident(), self.host)
                return b'picture'

        with patch.object(makina, 'render_text_image', draw):
            self.assertEqual(await self.deliver(), 'image')
        self.assertEqual(self.sent, [b'picture'])
        self.assertIn('render.fixture', [s['name'] for s in self.trace.spans])

    async def test_other_render_work_keeps_its_slots_and_text_still_requires_authorization(self):
        release = Event()
        running = [asyncio.create_task(self.pool.run(lambda: release.wait(3))) for _ in range(3)]
        try:
            async with asyncio.timeout(2):
                while len(self.pool._active) != 2 or self.pool._admitted != 3:
                    await asyncio.sleep(.001)
            self.assertEqual(await self.deliver(), 'text')
            self.valid = False
            with self.assertRaises(NativeReadError):
                await self.deliver()
            self.assertEqual(self.sent, [self.text])
        finally:
            release.set()
            await asyncio.gather(*running)
        self.assertTrue(await self.pool.run(lambda: True))

    async def test_cancelled_work_does_not_send_and_timed_out_work_only_sends_checked_text(self):
        for cancel in (True, False):
            started, release = Event(), Event()

            def draw(*_):
                started.set()
                release.wait(3)
                return b'late'

            with patch.object(makina, 'render_text_image', draw), patch.object(makina, 'LEASE', 1):
                task = asyncio.create_task(self.deliver())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    if cancel:
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                    else:
                        self.assertEqual(await task, 'text')
                    self.assertEqual(self.pool._admitted, 1)  # still drawing
                finally:
                    release.set()
            async with asyncio.timeout(2):
                while self.pool._admitted:
                    await asyncio.sleep(.001)
            self.assertEqual(self.sent, [] if cancel else [self.text])
            self.assertTrue(await self.pool.run(lambda: True))
