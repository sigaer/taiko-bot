"""Synthetic data only. No upstreams or legacy databases."""
import asyncio
from dataclasses import replace
import os
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

pytestmark = [pytest.mark.usefixtures("score_contracts"), pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]


def forbid(*args, **kwargs):
    pytest.fail("unexpected legacy data or network access")


@pytest.fixture
def policy(monkeypatch, tmp_path):
    import requests
    from da2.control import seed
    from da2.db import laboratory
    from taiko_bot.services.sync_dispatch_targets import SyncTarget

    for key in ["TAIKO_OFFLINE_ROOT", "TAIKO_BOT_ROOT", "TAIKO_RUNTIME_ROOT", "TAIKO_CENTER_ROOT",
                "TAIKO_USERDATA_DIR", "TAIKO_RUNTIME_ENV_FILE"]:
        monkeypatch.setenv(key, str(tmp_path / "hidden"))
    monkeypatch.setattr(sqlite3, "connect", forbid)
    monkeypatch.setattr(requests.Session, "request", forbid)
    run = str(uuid4())
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
    target = SyncTarget("local-test", "Local", "local snapshot", "local")
    with laboratory() as conn:
        args = (conn, run, "synthetic", "r3-v1", 1, 10)
        timing = dict(catalog_hour=19, catalog_minute=13, retry_seconds=11)
        seed(*args, [target], **timing)
        seed(*args, [target], **timing)
        yield args, target, timing
    assert not (tmp_path / "hidden").exists()


def test_schedule_rls_and_seed(policy):
    from da2 import control
    from da2.db import transaction
    from da2.runtime import activate
    from psycopg2.errors import InsufficientPrivilege

    args, target, timing = policy
    conn, run = args[:2]
    other = str(uuid4())
    activate(conn, 'control', other)
    with transaction(conn, "control", "loader") as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (other,))
        cur.execute("SELECT count(*) FROM control.sync_target")
        assert cur.fetchone() == (0,)
    control.seed(conn, other, *args[2:], [replace(target, id='peer')])
    assert control.schedule() == (19, 13, 'Asia/Shanghai', 11)
    assert control.targets() == [target]
    for role in ["app", "loader"]:
        with transaction(conn, "control", role) as cur:
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
            for table in ('recommendation', 'job_schedule', 'sync_target'):
                cur.execute(f"SELECT run_id::text FROM control.{table}")
                assert cur.fetchall() == [(run,)]
        with pytest.raises(InsufficientPrivilege), transaction(conn, "control", role) as cur:
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
            cur.execute("INSERT INTO control.sync_target VALUES(%s,8,'x','x','','local',1000)", (other,))
    for invalid in [[], [target, target], [replace(target, kind='http')], [replace(target, endpoint='https://invalid')]]:
        with pytest.raises(ValueError, match='invalid local dispatch'):
            control.seed(*args, invalid, **timing)
    with pytest.raises(ValueError, match='immutable job schedule'):
        control.seed(*args, [target], **dict(timing, retry_seconds=1))
    with pytest.raises(ValueError, match='invalid job schedule'):
        control.seed(*args, [target], **dict(timing, catalog_hour=24))
    with pytest.raises(ValueError, match='immutable sync targets'):
        control.seed(*args, [replace(target, label="unknown")], **timing)


def test_queue_retry_and_cold_catalog_trigger(policy):
    from taiko_bot.portfolio.precompute import PrecomputeQueue

    async def simulate():
        def prepare(*args):
            raise RuntimeError("simulated failure")

        now = [0]
        queue = PrecomputeQueue(prepare, clock=lambda: now[0])
        queue.submit("player", (1,))
        assert queue.pending["player"].due == 1
        now[0] = 1
        queue.start()
        try:
            async with asyncio.timeout(5):
                while not queue.pending or queue.pending["player"].due == 1:
                    await asyncio.sleep(.01)
                assert queue.pending["player"].due == 12
        finally:
            await queue.close()

    asyncio.run(simulate())
    subprocess.run([sys.executable, "-c", """
import sys
def guard(event, args):
    if event == 'open' and str(args[0]).startswith('/home/sigaer/taiko/'):
        raise AssertionError('legacy state')
    if event == 'sqlite3.connect' or event == 'socket.connect' and isinstance(args[1], tuple):
        raise AssertionError('legacy database or upstream')
sys.addaudithook(guard)
from taiko_bot.offline import song_update_task as task
job = task.scheduler.get_job(task.SCHEDULE_JOB_TAG)
assert not task.scheduler.running
assert str(job.trigger.timezone) == "Asia/Shanghai"
assert str(job.trigger.fields[5]) == "19" and str(job.trigger.fields[6]) == "13"
"""], check=True, timeout=30)


def test_local_publication_only(policy, tmp_path, monkeypatch):
    from da2.db import SQL, install
    from da2.runtime import activate
    from taiko_bot.services import sync_dispatch_server as server
    from taiko_store import PublicationStore

    args, target, timing = policy
    conn, run = args[:2]
    install(conn, "score", SQL / "score.sql")
    activate(conn, "score", run)
    hidden = tmp_path / "hidden"
    monkeypatch.setattr(server, "USERDATA_DIR", hidden)
    payload = {"profile": {"name": "QA"}, "achievement": {}, "songs": []}
    data = server.LocalUserdata("12345", hidden, b"raw", payload, b"compressed")
    offsite = replace(target, kind="http", endpoint="https://invalid")
    with pytest.raises(server.RequestError, match="unverified_dispatch_target"):
        server.forward_compressed_payload(offsite, data.userid, data.compressed_buffer)
    for unknown in [offsite, replace(target, timeout_ms=1), replace(target, id="unknown")]:
        with pytest.raises(server.RequestError, match="unverified_dispatch_target"):
            server.dispatch_to_target(unknown, data)
    assert server.dispatch_to_target(target, data)['ok']
    with PublicationStore(hidden, data.userid).shared() as store:
        reader = store.reader()
        assert reader.publication["sequence"] == 1
        assert reader.document() == payload
