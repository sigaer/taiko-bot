"""Immutable scheduling and routing parameters for one activated run."""

import math

from .runtime import activate, run_id, session


def seed(conn, run, version, policy, debounce, max_wait, targets, *,
         catalog_hour=9, catalog_minute=42, retry_seconds=30):
    from .db import install, transaction, SQL

    targets = list(targets)
    if not version or not targets or len({t.id for t in targets}) != len(targets) or any(
        not t.id or t.id.strip() != t.id or t.kind != "local" or t.endpoint
        or type(t.timeout_ms) is not int or not 0 < t.timeout_ms <= 2147483647 for t in targets
    ):
        raise ValueError("invalid local dispatch configuration")
    if (type(catalog_hour) is not int or not 0 <= catalog_hour < 24
            or type(catalog_minute) is not int or not 0 <= catalog_minute < 60
            or not math.isfinite(retry_seconds) or retry_seconds <= 0):
        raise ValueError("invalid job schedule")
    timing = (catalog_hour, catalog_minute, "Asia/Shanghai", float(retry_seconds))
    settings = (version, policy, float(debounce), float(max_wait))
    rows = [(i, t.id, t.label, t.description, t.kind, t.timeout_ms) for i, t in enumerate(targets)]
    install(conn, "control", SQL / "control.sql")
    activate(conn, "control", run)
    with transaction(conn, "control", "loader") as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(run),))
        cur.execute(
            "INSERT INTO control.recommendation VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (run, *settings),
        )
        if cur.rowcount:
            cur.execute("INSERT INTO control.job_schedule VALUES(%s,%s,%s,%s,%s)", (run, *timing))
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
        if _schedule(cur) != timing:
            raise ValueError("immutable job schedule changed")


def _schedule(cur):
    cur.execute("SELECT catalog_hour,catalog_minute,timezone,retry_seconds FROM control.job_schedule "
                "WHERE run_id=current_setting('taiko.run_id')::uuid")
    row = cur.fetchone()
    if not row:
        raise ValueError("missing job schedule")
    return row


def schedule():
    with session("control", readonly=True) as cur:
        return _schedule(cur)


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
