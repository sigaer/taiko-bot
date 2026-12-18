"""Drain internal publications only. Never retries external acquisitions or sends."""

from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from .. import events, runtime


def transfer_batch(limit=32):
    """Timer reconciles both fresh and uncertain internal handoffs, one per source per pass."""
    run = runtime.run_id()
    with runtime.session("score", readonly=True) as cur:
        cur.execute(
            """SELECT operation_id::text FROM score.outbox o
            WHERE kind='score.published' AND version=1 AND aggregate_id LIKE %s
              AND status IN ('pending','unknown')
              AND NOT EXISTS (SELECT FROM score.outbox e WHERE e.aggregate_id=o.aggregate_id
                  AND e.sequence<o.sequence AND e.status<>'delivered')
            ORDER BY sequence,operation_id LIMIT %s""",
            ("score/" + run + "/%", limit),
        )
        items = [r[0] for r in cur]
    return _drain(items, _transfer)


def _transfer(operation):
    events.transfer_publication(operation)
    events.acknowledge_publication(operation)


def _drain(items, action):
    completed = failed = 0
    for item in items:
        try:
            action(item)
        except Exception as err:
            # One unresolved source cannot authorize retries of an unrelated effect.
            print("publication deferred", type(err).__name__, flush=True)
            failed += 1
        else:
            completed += 1
    return completed, failed


def observe_batch(limit=32):
    """A committed cursor is the completion witness for enrolled players."""
    run = runtime.run_id()
    with runtime.session("portfolio", readonly=True) as cur:
        cur.execute(
            """SELECT o.operation_id::text,o.aggregate_id,o.sequence,o.effect_ref,o.digest
            FROM portfolio.outbox o JOIN portfolio.inbox i USING(operation_id,aggregate_id,sequence,digest)
            WHERE i.producer='score' AND o.kind='portfolio.observe' AND o.version=1
            AND o.aggregate_id LIKE %s AND o.status='pending'
            AND NOT EXISTS (SELECT FROM portfolio.outbox e WHERE e.aggregate_id=o.aggregate_id
              AND e.sequence<o.sequence AND e.status<>'delivered')
            ORDER BY o.sequence,o.operation_id LIMIT %s""",
            ("score/" + run + "/%", limit),
        )
        items = cur.fetchall()
    return _drain(items, _observe)


def _observe(task):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.publications import catch_up

    operation, aggregate, sequence, cid, digest = task
    player = aggregate.split("/", 2)[2]
    if str(uuid5(NAMESPACE_URL, aggregate + "/" + cid)) != operation:
        raise ValueError("operation mismatch")
    run = runtime.run_id()
    with runtime.session("score", readonly=True) as cur:
        cur.execute(
            """SELECT (sp.payload->'origin'->>'sequence')::bigint
            FROM score.outbox o JOIN da2_slim.score_snapshot sp
              ON sp.source_id=%s AND sp.payload->'origin'->>'commit_id'=o.effect_ref
              AND sp.payload->'origin'->>'logical_name'='current'
            WHERE o.operation_id=%s AND o.aggregate_id=%s AND o.digest=%s AND o.sequence=%s
            AND o.kind='score.published' AND o.status='delivered'""",
            (player, operation, aggregate, digest, sequence),
        )
        rows = cur.fetchall()
        if len(rows) != 1:
            raise ValueError("awaiting committed producer")
        expected = rows[0][0]
    # PG mode resolves all state via the run-scoped repository. These paths must never exist.
    root = Path("/nonexistent/da2")
    store = BatchStore(root, player)
    if store.cursor() is not None:
        catch_up(root, root, root / "songs", player)
        observed = store.cursor()
        if not observed or observed[0] < expected or (observed[0] == expected and observed[1] != cid):
            raise ValueError("inconsistent observation")
    else:
        # Without an enrolled batch the next foreground query consumes the latest head.
        with runtime.session("portfolio", readonly=True) as cur:
            cur.execute("SELECT 1 FROM portfolio.enrolled_scopes WHERE scope_key=%s", (player,))
            if cur.fetchone():
                raise ValueError("incomplete enrollment")
    with runtime.session("portfolio") as cur:
        cur.execute(
            """UPDATE portfolio.outbox SET status='delivered'
            WHERE operation_id=%s AND aggregate_id=%s AND sequence=%s AND effect_ref=%s
            AND digest=%s AND kind='portfolio.observe' AND status='pending'""",
            task,
        )
        if cur.rowcount != 1:
            raise ValueError("concurrent claim")


def serve(service, on_pass):
    """SIGTERM stops new polls and lets the current bounded batch finish."""
    import signal
    import threading

    from .production import settings
    from ..control import schedule

    if service not in ("timer", "worker") or service != settings()[0]:
        raise ValueError("invalid publication service")
    stopping = threading.Event()

    def stop(signum, frame):
        stopping.set()

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        interval = schedule()[3] if service == "timer" else 1
        if not 1 <= interval <= 300:
            raise ValueError("invalid publication interval")
        poll = transfer_batch if service == "timer" else observe_batch
        while not stopping.is_set():
            on_pass(*poll())
            if stopping.wait(interval):
                break
    finally:
        signal.signal(signal.SIGTERM, previous)
