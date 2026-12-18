"""Watch durable Publication changes for enrolled accounts from any writer."""
import asyncio
import ctypes
from functools import partial
import logging
import os
from pathlib import Path
import struct

from .batch import BatchStore
from .publications import catch_up, prepare_latest
from .precompute import PrecomputeQueue

LOG = logging.getLogger(__name__)
# Linux inotify_event, used by the native center service.
EVENT = struct.Struct('iIII')
MOVED_TO, OVERFLOW, IGNORED = 0x80, 0x4000, 0x8000


class PublicationMonitor:
    def __init__(self, root, userdata, songs):
        self.root, self.userdata, self.songs = Path(root), Path(userdata), Path(songs)
        self.postgres = 'TAIKO_DA2_RUN_ID' in os.environ
        self.listener = None
        self.lib = None if self.postgres else ctypes.CDLL(None,use_errno=True)
        self.fd = -1
        self.players = {}
        self.tasks = {}
        self.dirty = set()
        # Reserve pool capacity for incoming commands during startup replay.
        self.catchup_limit = asyncio.Semaphore(2) if self.postgres else None
        self.queue = PrecomputeQueue(partial(prepare_latest, self.root, self.userdata, self.songs))

    async def start(self):
        if self.postgres:
            from da2.score_wakeup import watch
            self.listener = asyncio.create_task(watch(self._schedule, self.queue.retry_seconds))
            from .calculation_worker import warm_public
            self.queue.start(warmup=partial(warm_public, self.root, self.songs))
            return
        self.fd = self.lib.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
        if self.fd == -1:
            raise OSError(ctypes.get_errno(),'opening Publication monitor')
        asyncio.get_running_loop().add_reader(self.fd,self._read)
        self.queue.start()
        for player in BatchStore.enrolled(self.root):
            self.enroll(player)

    def enroll(self, player):
        if self.postgres:
            self._schedule(player)
            return
        path = self.userdata/'.taiko-publications'/player
        wd = self.lib.inotify_add_watch(self.fd,os.fsencode(path),MOVED_TO)
        if wd == -1:
            if not path.is_dir():
                return
            raise OSError(ctypes.get_errno(),'watching Publication directory')
        if self.players.get(wd) != player:
            self.players[wd] = player
            self._schedule(player)  # Closes the gap between batch commit and registration.

    def _read(self):
        while True:
            try:
                data = os.read(self.fd,65536)
            except BlockingIOError:
                break
            pos = 0
            while pos<len(data):
                wd, mask, _, size = EVENT.unpack_from(data,pos)
                pos += EVENT.size
                name = data[pos:pos+size].rstrip(b'\0')
                pos += size
                if mask&OVERFLOW:
                    for player in self.players.values():
                        self._schedule(player)
                elif mask&IGNORED:
                    self.players.pop(wd,None)
                elif name==b'committed.json' and wd in self.players:
                    self._schedule(self.players[wd])

    def _schedule(self, player):
        self.dirty.add(player)
        if player not in self.tasks:
            self.tasks[player] = asyncio.create_task(self._run(player))

    async def _run(self, player):
        try:
            while player in self.dirty:
                self.dirty.remove(player)
                try:
                    work = partial(catch_up, self.root, self.userdata, self.songs, player)
                    if self.catchup_limit is None:
                        version = await asyncio.to_thread(work)
                    else:
                        async with self.catchup_limit:
                            version = await asyncio.to_thread(work)
                    if version is not None:
                        self.queue.submit(player, version)
                except Exception as error:
                    LOG.warning('Recommendation Publication catch-up failed (%s)',type(error).__name__)
                    await asyncio.sleep(self.queue.retry_seconds)
                    self.dirty.add(player)
        finally:
            self.tasks.pop(player,None)

    async def close(self):
        if self.listener:
            self.listener.cancel()
            await asyncio.gather(self.listener, return_exceptions=True)
            self.listener = None
        if self.fd>=0:
            asyncio.get_running_loop().remove_reader(self.fd)
            os.close(self.fd)
            self.fd = -1
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        await self.queue.close()
        self.players.clear()
        self.dirty.clear()
