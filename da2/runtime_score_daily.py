"""A row per model namespace and local day under the publication source lease."""

import json
from contextlib import contextmanager, nullcontext
from datetime import date

from taiko_store.daily import MAX_ARCHIVE_BYTES
from taiko_store.publication import PublicationError

from . import runtime


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


@contextmanager
def archive(store, namespace, writable, window=None):
    repo = store.repository
    if writable and (repo.sealed is None or not store.reader().manifest):
        repo.require_active_writer()
    elif repo.deleted:
        yield {}
        return
    # A standalone daily writer holds source SH. Its namespace transaction
    # serializes with other daily writers while the source cannot advance.
    session = runtime.session("score") if writable and store._mode == "shared" else nullcontext(repo.cursor)
    with session as cursor:
        if writable:
            cursor.execute("SAVEPOINT daily_archive")
        try:
            with _days(cursor, store, namespace, writable, window) as days:
                yield days
        except BaseException:
            if writable:
                cursor.execute("ROLLBACK TO SAVEPOINT daily_archive")
            raise
        finally:
            if writable:
                cursor.execute("RELEASE SAVEPOINT daily_archive")


@contextmanager
def _days(cursor, store, namespace, writable, window):
    scope = (*store.repository.scope, namespace)
    if writable:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("daily/" + "/".join(scope),))
    query = """SELECT day,payload FROM score.daily_measurement
               WHERE (run_id,partition_key,source_id,namespace)=(%s,%s,%s,%s)"""
    args = scope
    if window is not None:
        start, end = date.fromisoformat(window["from"]), date.fromisoformat(window["to"])
        if start > end:
            raise PublicationError("Invalid daily window")
        query += " AND day BETWEEN %s AND %s"
        args = (*scope, start, end)
    cursor.execute(query + " ORDER BY day", args)
    days = {key.isoformat(): value for key, value in cursor}
    before = {key: _encoded(row) for key, row in days.items()}
    yield days
    if before.keys() - days.keys():
        raise PublicationError("Daily deletion is not a score writer operation")
    changed = {key: _encoded(row) for key, row in days.items() if _encoded(row) != before.get(key)}
    if not changed:
        return
    if not writable:
        raise PublicationError("Daily reader cannot write")
    view = store.reader().manifest if store.repository.sealed else store.view()
    if not view or not view["files"]:
        raise PublicationError("Daily mutation requires an active publication")
    if len(_encoded(days).encode()) > MAX_ARCHIVE_BYTES:
        raise PublicationError("Daily archive limit exceeded")
    for day, value in changed.items():
        if date.fromisoformat(day).isoformat() != day:
            raise PublicationError("Invalid daily measurement date")
        cursor.execute(
            """INSERT INTO score.daily_measurement VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT(run_id,partition_key,source_id,namespace,day)
            DO UPDATE SET payload=EXCLUDED.payload""",
            (*scope, day, value),
        )
    store.fault("daily-archive-durable")
