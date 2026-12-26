"""Bound bot requests before acquiring a shared source lock or any PG lease."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import os
from weakref import WeakValueDictionary

from taiko_bot.runtime.request_timing import phase


# A source lease can nest a growth transaction, a recommendation snapshot
# and a fresh display receipt or authorization check. The pool itself can
# only time out an individual acquisition, not reserve the remaining depth.
_REQUEST_DEPTH = 4
_queues = WeakValueDictionary()


def pooled_bot():
    return (os.getenv('TAIKO_DA2_MODE') in ('acceptance', 'production')
            and os.getenv('TAIKO_DA2_SERVICE') == 'bot')


class _Queue:
    def __init__(self):
        from da2.ops.access import BUDGET
        self.limit = BUDGET['bot'][0]
        # Keep one request's headroom for other commands under the same
        # login, including the rules read when creating a GrowthEngine.
        self.slots = asyncio.Semaphore(max(1, self.limit // _REQUEST_DEPTH - 1))
        self.pending = set()


@asynccontextmanager
async def admission(actor_lock, *, wait, request_key=None):
    if not pooled_bot():
        async with actor_lock:
            yield True
        return

    # Only handlers keep the queue alive. The semaphore never outlives its
    # event loop or inherits waiters from a previous run.
    loop = asyncio.get_running_loop()
    queue = _queues.get(loop)
    if queue is None:
        _queues[loop] = queue = _Queue()
    # A duplicate of a slow in-flight message must not time out in the
    # actor queue and trigger a second (busy) reply. Once the first call
    # exits, its receipt or intent remains the sole authority for retries.
    ticket = (actor_lock, request_key) if request_key else object()
    if ticket in queue.pending:
        yield False
        return
    if len(queue.pending) >= queue.limit:
        raise TimeoutError('Makina request queue is full')
    queue.pending.add(ticket)
    try:
        async with AsyncExitStack() as held:
            with phase('makina.request_queue'):
                async with asyncio.timeout(wait):
                    # Keep repeated clicks off the shared slots. Neither
                    # wait owns a score lease or an idempotency claim.
                    await held.enter_async_context(actor_lock)
                    await held.enter_async_context(queue.slots)
            yield True
    finally:
        queue.pending.remove(ticket)
