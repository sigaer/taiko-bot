"""Real contention and cancellation on the dedicated PostgreSQL portfolio slot."""
from concurrent.futures import ThreadPoolExecutor
import os

import pytest

from test_growth_postgres import db

pytestmark = [pytest.mark.usefixtures("score_contracts"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]


def test_calculation_slot_releases_both_keys_before_the_next_background_job(db, monkeypatch):
    from time import monotonic, sleep
    from da2.growth import calculation_slot

    conn, run = db
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)

    def locks():
        with conn, conn.cursor() as cur:
            cur.execute("""SELECT l.mode,l.granted FROM pg_locks l
                           WHERE l.locktype='advisory' AND l.objsubid=1
                             AND (l.classid::bigint << 32 | l.objid::bigint)
                               IN (hashtextextended(%s,0),hashtextextended(%s,0))""",
                        (run + "/portfolio-priority", run + "/portfolio-worker"))
            return cur.fetchall()

    order = []

    def work(interactive):
        with calculation_slot(interactive, .005):
            order.append(interactive)

    deadline = monotonic() + 15
    with ThreadPoolExecutor(2) as pool:
        with calculation_slot(False, .005):
            foreground = pool.submit(work, True)
            while ("ShareLock", True) not in locks():
                assert monotonic() < deadline
                sleep(.005)
            next_job = pool.submit(work, False)
            while locks().count(("ExclusiveLock", False)) < 2:
                assert monotonic() < deadline
                sleep(.005)
            assert order == []
        foreground.result(timeout=15)
        next_job.result(timeout=15)
    assert order == [True, False]
    assert locks() == []


def test_cancelled_calculation_keeps_the_original_error_if_its_session_is_lost(db, monkeypatch):
    from contextlib import contextmanager
    from da2 import growth

    _, run = db
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
    dedicated = growth.dedicated
    sessions = []

    @contextmanager
    def observe(domain):
        with dedicated(domain) as conn:
            sessions.append(conn)
            yield conn

    monkeypatch.setattr(growth, "dedicated", observe)
    cancellation = RuntimeError("cancelled before connection loss")
    with pytest.raises(RuntimeError) as failure:
        with growth.calculation_slot(True, .005):
            sessions[0].close()
            raise cancellation
    assert failure.value is cancellation
    assert "Calculation lock cleanup failed" in cancellation.__notes__[0]
    with growth.calculation_slot(False, .005):
        assert sessions[0].closed and not sessions[1].closed
    assert sessions[1].closed
