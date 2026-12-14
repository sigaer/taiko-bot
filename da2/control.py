"""Immutable scheduling and routing parameters for one activated run."""

from .runtime import activate, run_id, session


def seed(conn, run, version, policy, debounce, max_wait, targets):
    from .db import install, transaction, SQL

    if not version or not targets or any(t.kind != "local" or t.endpoint for t in targets):
        raise ValueError("invalid local dispatch configuration")
    settings = (version, policy, float(debounce), float(max_wait))
    rows = [(i, t.id, t.label, t.description, t.kind, t.timeout_ms) for i, t in enumerate(targets)]
    install(conn, "control", SQL / "control.sql")
    activate(conn, "control", run)
    with transaction(conn, "control", "loader") as cur:
        cur.execute(
            "INSERT INTO control.recommendation VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (run, *settings),
        )
        if cur.rowcount:
            cur.executemany(
                "INSERT INTO control.sync_target VALUES(%s,%s,%s,%s,%s,%s,%s)", [(run, *row) for row in rows]
            )
        cur.execute(
            "SELECT version,policy,debounce_seconds,max_wait_seconds FROM control.recommendation WHERE run_id=%s",
            (run,),
        )
        if cur.fetchone() != settings:
            raise ValueError("immutable control policy changed")
        cur.execute(
            "SELECT ordinal,id,label,description,kind,timeout_ms FROM control.sync_target WHERE run_id=%s ORDER BY ordinal",
            (run,),
        )
        if cur.fetchall() != rows:
            raise ValueError("immutable sync targets changed")


def recommendation():
    with session("control", readonly=True) as cur:
        cur.execute(
            "SELECT policy,debounce_seconds,max_wait_seconds FROM control.recommendation WHERE run_id=%s",
            (run_id(),),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("missing recommendation policy")
        return row


def targets():
    from taiko_bot.services.sync_dispatch_targets import SyncTarget

    with session("control", readonly=True) as cur:
        cur.execute(
            "SELECT id,label,description,kind,timeout_ms FROM control.sync_target WHERE run_id=%s ORDER BY ordinal",
            (run_id(),),
        )
        rows = [SyncTarget(*row[:4], timeout_ms=row[4]) for row in cur]
        if not rows:
            raise ValueError("no sync targets configured")
        return rows
