"""Simulated render delays and a second dispatcher sharing only the durable ledger."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from test_r2c_delivery import worker
from taiko_bot.makina import service, visits


async def slow(w, actor, case):
    sent = []
    key = 'render-' + case
    preflight, replace = asyncio.Event(), asyncio.Event()

    async def deliver(send):
        return await service.handle_text(
            actor, 'makina', w.fx.reader, w.engine, None, send_rendered=send,
            request_key=key, conversation='lab', clock=lambda: w.now)

    async def render(_reply, verify):
        preflight.set()
        await replace.wait()
        # Same last check as the real transport after render / media setup.
        verify()
        sent.append('first')

    async def redeliver(_reply, verify):
        verify()
        sent.append('second')
        if case == 'failed':
            return False

    first = asyncio.create_task(deliver(render))
    await asyncio.wait_for(preflight.wait(), 5)
    try:
        w.now += visits.LEASE + 1
        if case != 'alone':
            with worker():
                await deliver(redeliver)
    finally:
        replace.set()
        await asyncio.wait_for(first, 5)
    with w.engine.ledger.snapshot() as conn:
        visits_count = conn.execute('SELECT COUNT(*) FROM makina_visit WHERE request_key=?', (key,)).fetchone()[0]
    return sent, visits_count


RESULTS = {'alone': (['first'], 1), 'delivered': (['second'], 1), 'failed': (['second'], 0)}


class LeaseBoundary(unittest.TestCase):
    def test_slow_render_does_not_repeat_another_dispatchers_message(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = Room(root)
            for case, expected in RESULTS.items():
                with self.subTest(case=case):
                    self.assertEqual(asyncio.run(slow(w, w.fx.actor, case)), expected)
