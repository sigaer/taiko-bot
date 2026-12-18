from contextlib import closing
from hashlib import sha256
import json
from types import SimpleNamespace
import sqlite3

import pytest

from da2.shards import export_shard, verify_coverage
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio import sheet_history
from taiko_store import practice_evidence as evidence


def portfolio(root, index, *, batches=2, events=2, delivery=True, prepared=True):
    store = BatchStore(root, f"player-{index}", makina_root=None)
    with store._transaction(create=True) as db:
        for n in reversed(range(batches)):
            db.execute(
                "INSERT INTO batches VALUES(?,?,?,?,?,?,?)",
                (str(n), "snap", "f", None, '{"candidatePool": []}', "{}", "{}"),
            )
        for n in reversed(range(events)):
            key = ("0", f"a{n}", "GoalAchieved", "synthetic")
            body = json.dumps(dict(zip(("batchId", "actionId", "eventType", "sourceId"), key)))
            # Non-contiguous rowids and reverse alphabetical order.
            db.execute(
                "INSERT INTO events(rowid,batch,action,type,source,body) VALUES(?,?,?,?,?,?)",
                ((events - n) * 2, *key, body),
            )
        if delivery:
            sheet_history.save(db, "0", ["a1", "a0"], "2026-12-14")
            sheet_history.save(db, "0", [], "2026-12-14", growth={"points": 1})
        if prepared:
            db.execute("INSERT INTO publication_head VALUES (1,NULL,'snap','f','{}')")
            db.execute("INSERT INTO prepared_pool VALUES (1,'token',NULL,'{}')")
    return store.path


def practice(root, *, watches=1, receipts=2, drop_first=0):
    root.mkdir()
    store = SimpleNamespace(base=root)
    with closing(evidence._connect(store, create=True)) as db, db:
        for chart in range(watches):
            db.execute("INSERT INTO watch VALUES (?,1)", (str(chart),))
        for seq in reversed(range(1, receipts + 1)):
            manifest = evidence._json(dict(commitId=str(seq), sequence=seq))
            db.execute(
                "INSERT INTO receipt VALUES (?,?,?,?,?)",
                (str(seq), seq, manifest, "null", evidence._hash(manifest + "\nnull")),
            )
            for chart in range(drop_first if seq == 1 else 0, watches):
                db.execute(
                    "INSERT INTO chart VALUES (?,?,?,?)", (str(seq), str(chart), "[]", evidence._hash("[]"))
                )
    return evidence._path(store)


def test_portfolio_order_nulls_scope_and_raw_digest(tmp_path):
    path = portfolio(tmp_path, 1)
    original = path.read_bytes()
    part = export_shard(path, "portfolio", "player")
    assert part == export_shard(path, "portfolio", "player")
    assert part.source_sha256 == sha256(original).hexdigest()
    assert path.read_bytes() == original
    assert part.digest != export_shard(path, "portfolio", "another").digest
    rows = part.tables
    assert [(r[1], r[2]) for r in rows["batches"]] == [(1, "1"), (2, "0")]
    assert [(r[1], r[3]) for r in rows["events"]] == [(2, "a1"), (4, "a0")]
    assert rows["batches"][0][5:7] == (None, '{"candidatePool": []}')
    assert rows["bot_sheet_delivery"][0][-1] is None
    assert rows["prepared_pool"][0][-2] is None


@pytest.mark.parametrize("table", ["receipt", "chart"])
def test_practice_order_and_checksums(tmp_path, table):
    path = practice(tmp_path / "snapshot")
    part = export_shard(path, "practice", "scope")
    assert [r[3] for r in part.tables["receipt"]] == [2, 1]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE {table} SET checksum='wrong'")
    with pytest.raises(ValueError, match="checksum"):
        export_shard(path, "practice", "scope")


def test_invalid_enrollment_and_malformed_portfolio(tmp_path):
    path = practice(tmp_path / "snapshot")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE watch SET start_sequence=2")
    with pytest.raises(ValueError, match="enrollment"):
        export_shard(path, "practice", "scope")
    path = portfolio(tmp_path, 0)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE events SET source='different'")
    with pytest.raises(ValueError, match="event key"):
        export_shard(path, "portfolio", "scope")


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_sidecar_blocks_stale_main_file_export(tmp_path, suffix):
    path = portfolio(tmp_path, 1)
    path.with_name(path.name + suffix).touch()
    with pytest.raises(ValueError, match="sidecar"):
        export_shard(path, "portfolio", "p")


def test_reject_unrecognized_sources(tmp_path):
    path = tmp_path / "empty"
    with pytest.raises(FileNotFoundError):
        export_shard(path, "portfolio", "p")
    assert not path.exists()
    path.touch()
    assert export_shard(path, "portfolio", "p").tables == {}
    with pytest.raises(ValueError, match="version"):
        export_shard(path, "practice", "p")
    symlink = tmp_path / "link"
    symlink.symlink_to(path)
    with pytest.raises(ValueError, match="regular"):
        export_shard(symlink, "portfolio", "p")
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE events(id TEXT PRIMARY KEY) WITHOUT ROWID")
    with pytest.raises(ValueError, match="rowid"):
        export_shard(path, "portfolio", "p")


def synthetic_shards(tmp_path):
    """Generate synthetic inputs at the audited family and table counts."""
    for i in range(93):
        if i < 90:
            path = portfolio(
                tmp_path, i, batches=3 + (i < 12), events=60 + (i < 25), delivery=i < 88, prepared=i < 25
            )
            if i >= 48:
                with closing(sqlite3.connect(path)) as db:
                    db.execute("DROP TABLE publication_head")
                    db.execute("DROP TABLE prepared_pool")
        else:
            path = tmp_path / f"empty-{i}"
            path.touch()
        yield export_shard(path, "portfolio", str(i))
    for i in range(88):
        path = practice(
            tmp_path / f"practice-{i}",
            watches=57 if i == 0 else 22 + (i <= 44),
            receipts=53 if i == 0 else 1,
            drop_first=50 if i == 0 else 0,
        )
        yield export_shard(path, "practice", str(i))


def test_synthetic_inventory_counts(tmp_path):
    inventory = {
        "portfolio": dict(
            files=93,
            empty=3,
            tables=dict(
                batches=dict(files=90, rows=282),
                events=dict(files=90, rows=5425),
                publication_head=dict(files=48, rows=25),
                prepared_pool=dict(files=48, rows=25),
                bot_sheet_delivery=dict(files=88, rows=176),
            ),
        ),
        "practice": dict(
            files=88,
            empty=0,
            tables=dict(
                watch=dict(files=88, rows=2015),
                receipt=dict(files=88, rows=140),
                chart=dict(files=88, rows=4929),
            ),
        ),
    }
    verify_coverage(synthetic_shards(tmp_path), inventory)
    single = export_shard(tmp_path / "empty-90", "portfolio", "90")
    with pytest.raises(ValueError, match="duplicate"):
        verify_coverage([single, single], inventory)
    with pytest.raises(ValueError, match="count"):
        verify_coverage([single], inventory)


def test_backup_changed_during_read_is_rejected(tmp_path, monkeypatch):
    from da2 import shards

    path = portfolio(tmp_path, 1)
    validate = shards._validate_portfolio

    def change_after_validation(tables):
        validate(tables)
        path.rename(path.with_suffix(".old"))
        path.touch()

    monkeypatch.setattr(shards, "_validate_portfolio", change_after_validation)
    with pytest.raises(ValueError, match="unstable"):
        export_shard(path, "portfolio", "p")


def test_unique_sequence_is_required(tmp_path):
    path = practice(tmp_path / "snapshot")
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE receipt")
        db.execute(
            "CREATE TABLE receipt(publication TEXT PRIMARY KEY, sequence INTEGER NOT NULL,"
            "manifest TEXT NOT NULL, meta TEXT NOT NULL, checksum TEXT NOT NULL)"
        )
    with pytest.raises(ValueError, match="uniqueness"):
        export_shard(path, "practice", "scope")
