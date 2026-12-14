import json
import os
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import pytest

pytestmark = pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")


@pytest.fixture
def db():
    from da2.db import laboratory, install, SQL

    with laboratory() as conn:
        for domain in ("score", "portfolio"):
            install(conn, domain, SQL / (domain + ".sql"))
        yield conn


def test_actual_publication_sql_only(db, tmp_path):
    from da2.score_repo import ScoreRepository, import_source, import_deleted
    from da2.snapshot import Snapshot, deleted
    from taiko_store.publication import PublicationStore
    from da2.engine import Engine
    from da2.db import transaction

    doc = {
        "songs": [dict(song_no="001", level=3, stage_cnt=1)],
        "profile": {"name": "QA\t猫\\N\n"},
        "achievement": {},
        "x": [1.25, None, True],
    }
    raw = json.dumps(doc, ensure_ascii=False).encode()
    name = "history/data_20261214_000000_000001.json"
    store = PublicationStore(tmp_path, "qa")
    with store.exclusive():
        store.commit({"current": raw, name: raw})
    e = Engine(db, "score", "publication", str(uuid4()), "1")
    snap = Snapshot(tmp_path, "qa")
    assert import_source(e, snap) == "verified"
    assert import_source(e, snap) == "verified"
    tmp_path.rename(tmp_path.with_suffix(".hidden"))
    assert ScoreRepository(db, e.run).view("qa") == [("current", doc), (name, doc)]
    with transaction(db, "score") as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(uuid4()),))
        for view in ("visible_document", "visible_chart", "visible_field"):
            cur.execute(f"SELECT count(*) FROM score.{view} WHERE run_id=%s", (e.run,))
            assert cur.fetchone() == (0,)
    hidden = tmp_path.with_suffix(".hidden")
    backup = hidden / ".manual_deleted" / ("qa-" + "f" * 32)
    backup.mkdir(parents=True)
    (backup / "a.json").write_bytes(raw)
    assert import_deleted(e, *next(deleted(hidden))) == "quarantined"
    with transaction(db, "score", "loader") as cur:
        cur.execute("SELECT original_bytes FROM score.deleted_file WHERE run_id=%s", (e.run,))
        assert bytes(cur.fetchone()[0]) == raw


def test_all_shards_pg_twice(db, tmp_path):
    from da2.engine import Engine
    from da2.relations import import_shard
    from da2.db import transaction
    from test_shards import synthetic_shards

    engines = {d: Engine(db, d, "shards", str(uuid4()), "1") for d in ["portfolio", "score"]}
    for i, s in enumerate(synthetic_shards(tmp_path)):
        engine = engines["portfolio" if s.family == "portfolio" else "score"]
        assert import_shard(engine, s) == "verified"
        assert import_shard(engine, s) == "verified"
    assert i == 180
    for d, size, names, expected in [
        ("score", 88, ["evidence_chart", "evidence_watch", "evidence_receipt"], 7084),
        (
            "portfolio",
            93,
            ["events", "bot_sheet_delivery", "batches", "publication_head", "prepared_pool"],
            5933,
        ),
    ]:
        with transaction(db, d, "loader") as cur:
            run = engines[d].run
            cur.execute(f"SELECT count(*) FROM {d}.shard WHERE run_id=%s", (run,))
            assert cur.fetchone()[0] == size
            count = 0
            for table in names:
                cur.execute(f"SELECT count(*) FROM {d}.{table} WHERE run_id=%s", (run,))
                count += cur.fetchone()[0]
            assert count == expected


def test_concurrent_resume_and_conflict(db):
    from da2.engine import Engine
    from da2.db import laboratory, transaction

    snapshot = str(uuid4())

    def load(_):
        with laboratory() as conn:
            e = Engine(conn, "score", "synthetic", snapshot, "1")
            return e.load("key", {"source": [("x", "empty", False)]})

    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(load, range(8))) == {"verified"}
    e = Engine(db, "score", "synthetic", snapshot, "1")
    assert e.load("key", {"source": [("x", "legacy", True)]}) == "quarantined"
    assert load(0) == "quarantined"
    with transaction(db, "score", "loader") as cur:
        cur.execute("SELECT kind FROM score.source WHERE run_id=%s", (e.run,))
        assert cur.fetchall() == [("empty",)]


def test_atomic_failure_and_role_boundaries(db):
    from da2.engine import Engine
    from da2.db import transaction
    from psycopg2.errors import InsufficientPrivilege

    e = Engine(db, "score", "synthetic", str(uuid4()), "1")
    rows = {"source": [("x", "empty", False)], "raw_record": [("x", "bad", 1, b"x")]}
    assert e.load("bad", rows) == "failed"
    with transaction(db, "score", "loader") as cur:
        cur.execute("SELECT count(*) FROM score.source WHERE run_id=%s", (e.run,))
        assert cur.fetchone() == (0,)
    for role, stmt in [
        ("app", "SELECT * FROM score.raw_record"),
        ("loader", "SELECT * FROM portfolio.shard"),
        ("app", "INSERT INTO portfolio.shard DEFAULT VALUES"),
        ("loader", "DELETE FROM score.source"),
    ]:
        with pytest.raises(InsufficientPrivilege), transaction(db, "score", role) as cur:
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (e.run,))
            cur.execute(stmt)


def test_duplicate_effect_gap_and_rollback(db):
    from da2.events import accept, enqueue, claim
    from da2.db import transaction

    op, group = str(uuid4()), str(uuid4())
    with transaction(db, "score") as cur:
        args = (cur, "score", op, group, 1, "changed", 1, "qa", b"event")
        assert enqueue(*args) and not enqueue(*args)
        assert claim(cur, "score", op) == ("qa",)
    with transaction(db, "score") as cur:
        assert claim(cur, "score", op) is None

    def apply(cur, seq=1, payload=b"event"):
        return accept(cur, "portfolio", "score", op if seq == 1 else str(uuid4()), group, seq, payload)

    with pytest.raises(RuntimeError), transaction(db, "portfolio") as cur:
        assert apply(cur)
        raise RuntimeError("simulated crash")
    with transaction(db, "portfolio") as cur:
        assert apply(cur) and not apply(cur)
        with pytest.raises(ValueError, match="conflict"):
            apply(cur, payload=b"corrupt")
        with pytest.raises(ValueError, match="gap"):
            apply(cur, seq=3)


def test_reject_unexpected_database(monkeypatch):
    from da2.db import laboratory

    monkeypatch.setenv("DA2_TEST_DB", "production")
    with pytest.raises(ValueError), laboratory():
        pass


def test_failed_dependency_can_resume(db):
    from da2.db import transaction
    from da2.engine import Engine
    from hashlib import sha256

    e = Engine(db, "score", "dependencies", str(uuid4()), "1")
    # Rehearse a checkpoint failure and a safe retry without committing partial rows.
    raw = ("x", sha256(b"v").hexdigest(), 1, b"v")
    source = ("x", "empty", False)
    assert e.load("k", {"raw_record": [raw], "source": [source]}) == "failed"
    assert e.load("k", {"source": [source], "raw_record": [raw]}) == "verified"
    with transaction(db, "score", "loader") as cur:
        cur.execute("SELECT count(*) FROM score.raw_record WHERE run_id=%s", (e.run,))
        assert cur.fetchone() == (1,)


def test_cli_partition_isolation(db, tmp_path):
    from da2.__main__ import score, report
    from da2.engine import Engine

    (tmp_path / "legacydata.json").write_bytes(b'{"songs":[]}')
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken/data_invalid.json").symlink_to(tmp_path / "legacydata.json")
    e = Engine(db, "score", "cli", str(uuid4()), "1")
    score(e, tmp_path)
    stats = report(e)["partitions"]
    assert stats["quarantined"]["count"] == stats["failed"]["count"] == 1


def test_export_manifest_and_no_overwrite(db, tmp_path):
    from da2.engine import Engine
    from da2.evidence import export_partition
    from hashlib import sha256

    e = Engine(db, "score", "test-export", str(uuid4()), "v1")
    rows = {"source": [("qa", "empty", False)], "material": []}
    assert e.load("p", rows) == "verified"
    dest = tmp_path / "partition.jsonl"
    with pytest.raises(ValueError):
        export_partition(e, "p", ["source"], dest)
    assert not dest.exists()
    assert export_partition(e, "p", rows, dest) == sha256(dest.read_bytes()).hexdigest()
    assert dest.stat().st_mode & 0o777 == 0o600
    assert json.loads(dest.read_bytes().splitlines()[0])["metadata"]["run_id"] == e.run
    with pytest.raises(FileExistsError):
        export_partition(e, "p", rows, dest)
