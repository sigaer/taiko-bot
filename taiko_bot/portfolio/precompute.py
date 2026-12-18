"""One pending deadline per player and one consumer for the existing calculation slot."""
import asyncio
from dataclasses import dataclass
import logging
import math
import os
from time import monotonic

LOG = logging.getLogger(__name__)


def seconds(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be a positive duration')
    return value


@dataclass(frozen=True)
class Pending:
    version: tuple
    first: float
    due: float


class PrecomputeQueue:
    def __init__(self, prepare, *, clock=monotonic):
        self.prepare = prepare
        self.clock = clock
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            from da2.control import recommendation, schedule
            _, self.delay, self.limit = recommendation()
            self.retry_seconds = schedule()[3]
        else:
            self.retry_seconds = 30
            self.delay = seconds('TAIKO_RECOMMENDATION_DEBOUNCE_SECONDS', 10)
            self.limit = seconds('TAIKO_RECOMMENDATION_MAX_WAIT_SECONDS', 30)
        self.pending = {}
        self.running = None
        self.changed = asyncio.Event()
        self.task = None

    def submit(self, player, version):
        prior = self.pending.get(player)
        if (prior and prior.version[0] >= version[0]) or self.running == (player, version):
            return
        now = self.clock()
        first = prior.first if prior else now
        self.pending[player] = Pending(version, first, min(first + self.limit, now + self.delay))
        self.changed.set()

    async def _run(self, warmup=None):
        # Only the existing consumer waits. Bot startup and held sheets do not.
        if warmup is not None:
            started = monotonic()
            try:
                if await asyncio.to_thread(warmup):
                    LOG.info('R3 public inputs ready in %.3fs', monotonic() - started)
            except Exception as error:
                LOG.warning('R3 public warmup skipped (%s)', type(error).__name__)
        while True:
            self.changed.clear()
            if not self.pending:
                await self.changed.wait()
                continue
            player = min(self.pending, key=lambda key: self.pending[key].due)
            work = self.pending[player]
            delay = work.due - self.clock()
            if delay > 0:
                try:
                    await asyncio.wait_for(self.changed.wait(), delay)
                except asyncio.TimeoutError:
                    pass
                continue
            del self.pending[player]
            self.running = player, work.version
            try:
                await asyncio.to_thread(self.prepare, player, work.version)
            except Exception as error:
                LOG.warning('Recommendation preparation failed (%s): %s',
                            type(error).__name__, error, exc_info=True)
                if player not in self.pending:
                    now = self.clock()
                    self.pending[player] = Pending(work.version, now, now + self.retry_seconds)
            finally:
                self.running = None

    def start(self, *, warmup=None):
        self.task = asyncio.create_task(self._run(warmup))

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        self.pending.clear()
