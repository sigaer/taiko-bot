"""Transaction-scoped hints. Only committed, readable score heads drive work."""
import asyncio
import logging
from uuid import UUID

from psycopg2 import sql

from .db import transaction
from .runtime import dedicated, run_id, session

LOG = logging.getLogger(__name__)


def _channel(run):
    return 'taiko_score_' + UUID(run).hex


def notify(cursor, run):
    # PostgreSQL notifications are visible across roles. Never send a player,
    # operation id, commit id or data in the payload.
    cursor.execute("SELECT pg_notify(%s,'')", (_channel(run),))


def _heads():
    from .growth import enrolled

    players = enrolled()
    with session('score', readonly=True) as cur:
        cur.execute("""SELECT source_id,commit_id FROM score.head h
                       WHERE run_id=%s AND source_id=ANY(%s)
                         AND NOT EXISTS (SELECT 1 FROM score.current_seal s WHERE s.run_id=h.run_id AND s.source_id=h.source_id)""",
                    (run_id(), players))
        return dict(cur.fetchall())


async def _listen(conn, schedule, retry):
    with transaction(conn, 'score') as cur:
        cur.execute(sql.SQL("LISTEN {}").format(sql.Identifier(_channel(run_id()))))
    # Subscribe first, then recover missed commits and pending precomputations.
    # Reconcile periodically too, including registrations from other processes.
    known = {}
    loop = asyncio.get_running_loop()
    fd = conn.fileno()
    while True:
        heads = await asyncio.to_thread(_heads)
        for player, commit in heads.items():
            if known.get(player) != commit:
                schedule(player)
        known = heads
        wake = asyncio.Event()
        loop.add_reader(fd, wake.set)
        try:
            try:
                await asyncio.wait_for(wake.wait(), retry)
            except asyncio.TimeoutError:
                pass
        finally:
            loop.remove_reader(fd)
        conn.poll()
        conn.notifies.clear()


async def watch(schedule, retry):
    while True:
        try:
            with dedicated("score") as conn:
                await _listen(conn, schedule, retry)
        except Exception as error:
            LOG.warning('Recommendation score listener failed (%s)', type(error).__name__)
            await asyncio.sleep(retry)
