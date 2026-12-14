"""Extract approved standalone SQLite snapshots. No discovery of player files.

Rows are import material, not runtime repositories. A caller must supply a
distinct stable namespace per source, including sources with zero tables.
"""

from collections import Counter
from contextlib import closing
import csv
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import stat


COLUMNS = {
    "portfolio": {
        "batches": ("id", "snapshot", "fingerprint", "sequence", "material", "baseline", "state"),
        "events": ("batch", "action", "type", "source", "body"),
        "bot_sheet_delivery": ("id", "batch", "actions", "at", "growth"),
        "publication_head": ("id", "sequence", "snapshot", "fingerprint", "baseline"),
        "prepared_pool": ("id", "token", "expiry", "result"),
    },
    "practice": {
        "watch": ("chart", "start_sequence"),
        "receipt": ("publication", "sequence", "manifest", "meta", "checksum"),
        "chart": ("publication", "chart", "rows", "checksum"),
    },
}
# In this revision all primary keys are leading columns in declaration order.
KEY_SIZE = {"events": 4, "chart": 2}
INTEGER_IDS = {"bot_sheet_delivery", "publication_head", "prepared_pool"}
NULLABLE = {
    ("batches", "sequence"),
    ("publication_head", "sequence"),
    ("bot_sheet_delivery", "growth"),
    ("prepared_pool", "expiry"),
}
SCOPES = {"portfolio": "player_key", "practice": "source_key"}
PROFILES = {"portfolio": {0: 3, 2: 2, 3: 40, 5: 48}, "practice": {3: 88}}


@dataclass(frozen=True)
class Shard:
    family: str
    scope_key: str
    digest: str
    tables: dict[str, list[tuple]]
    source_sha256: str


def _kind(table, column):
    if column in {"sequence", "start_sequence"} or (column == "id" and table in INTEGER_IDS):
        return "INTEGER"
    return "TEXT"


def _version(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected a standalone regular SQLite snapshot")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("sidecar present: supply a complete SQLite backup")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_schema(db, family):
    if family == "practice":
        if (
            db.execute("PRAGMA application_id").fetchone()[0],
            db.execute("PRAGMA user_version").fetchone()[0],
        ) != (1413566533, 1):
            raise ValueError("unsupported practice evidence version")
    tables = set()
    objects = db.execute("SELECT name,type FROM sqlite_master WHERE type IN ('table','view')")
    for table, kind in objects:
        if table.startswith("sqlite_"):
            continue
        if kind != "table" or table not in COLUMNS[family]:
            raise ValueError("unsupported SQLite table")
        try:
            db.execute(f'SELECT rowid FROM "{table}" LIMIT 0')
        except sqlite3.OperationalError as error:
            raise ValueError("missing source rowid") from error
        tables.add(table)
        columns = list(db.execute(f'PRAGMA main.table_xinfo("{table}")'))
        expected = COLUMNS[family][table]
        if tuple(row[1] for row in columns) != expected:
            raise ValueError("source columns changed")
        for i, name, declared, _, _, pk, hidden in columns:
            if (
                hidden
                or declared.upper() != _kind(table, name)
                or pk != (i + 1 if i < KEY_SIZE.get(table, 1) else 0)
            ):
                raise ValueError("source type or primary key changed")
    if family == "practice":
        if tables != set(COLUMNS[family]):
            raise ValueError("incomplete practice evidence schema")
        if not any(
            unique
            and not partial
            and [r[2] for r in db.execute("SELECT * FROM pragma_index_info(?)", (name,))] == ["sequence"]
            for _, name, unique, _, partial in db.execute("PRAGMA index_list(receipt)")
        ):
            raise ValueError("practice sequence uniqueness missing")
    elif tables:
        if not {"batches", "events"} <= tables or (
            ("publication_head" in tables) != ("prepared_pool" in tables)
        ):
            raise ValueError("incomplete portfolio schema")
    return tables


def _validate_practice(tables):
    watches = {chart: start for _, _, chart, start in tables["watch"]}
    sequences = {}
    for _, _, publication, seq, manifest, meta, checksum in tables["receipt"]:
        if hashlib.sha256((manifest + "\n" + meta).encode()).hexdigest() != checksum:
            raise ValueError("practice receipt checksum")
        doc = json.loads(manifest)
        if doc["commitId"] != publication or doc["sequence"] != seq:
            raise ValueError("practice receipt identity")
        sequences[publication] = seq
    for _, _, publication, chart, rows, checksum in tables["chart"]:
        if hashlib.sha256(rows.encode()).hexdigest() != checksum:
            raise ValueError("practice chart checksum")
        if publication not in sequences or chart not in watches or sequences[publication] < watches[chart]:
            raise ValueError("practice chart reference or enrollment")


def _validate_portfolio(tables):
    batches = {r[2] for r in tables.get("batches", ())}
    for _, _, batch, action, kind, source, body in tables.get("events", ()):
        event = json.loads(body)
        if batch not in batches or (batch, action, kind, source) != (
            event["batchId"],
            event["actionId"],
            event["eventType"],
            event["sourceId"],
        ):
            raise ValueError("portfolio event key mismatch")
    if any(r[3] not in batches for r in tables.get("bot_sheet_delivery", ())):
        raise ValueError("delivery points at absent batch")


def _frame(digest, values):
    # The producer only allows TEXT, INTEGER and NULL. Never parse/reserialize
    # nested payload text to compute this digest.
    record = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    digest.update(len(record).to_bytes(8, "big"))
    digest.update(record)


def export_shard(path: Path, family: str, scope_key: str) -> Shard:
    """Extract one frozen, standalone backup. Refuse live WAL and sidecars."""
    if family not in COLUMNS or not isinstance(scope_key, str) or not scope_key or "\0" in scope_key:
        raise ValueError("missing partition identity")
    path = Path(path).absolute()
    version = _version(path)
    with path.open("rb") as f:
        source_sha256 = hashlib.file_digest(f, "sha256").hexdigest()
    digest = hashlib.sha256()
    _frame(digest, ("shard-v1", family, scope_key))
    tables = {}
    # immutable prevents SQLite from creating shared memory in the input
    # directory, including for standalone backups of WAL-mode databases.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        present = _check_schema(db, family)
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity failure")
        for table, columns in COLUMNS[family].items():
            if table not in present:
                continue
            rows = tables[table] = []
            _frame(digest, (table, *columns))
            for row in db.execute(f'SELECT rowid,* FROM "{table}" ORDER BY rowid'):
                for column, cell in zip(columns, row[1:], strict=True):
                    if cell is None and (table, column) in NULLABLE:
                        continue
                    if type(cell) is not (int if _kind(table, column) == "INTEGER" else str):
                        raise ValueError("unexpected SQLite value type")
                rows.append((scope_key, *row))
                _frame(digest, row)
        if family == "practice":
            _validate_practice(tables)
        else:
            _validate_portfolio(tables)
    if _version(path) != version:
        raise ValueError("unstable SQLite snapshot")
    return Shard(family, scope_key, digest.hexdigest(), tables, source_sha256)


def audit_inventory(review_dir: Path) -> dict:
    """Verify the ADR-001 baseline metadata, without opening any player file."""

    def read(name):
        with (review_dir / name).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    profiles = read("sqlite_profile.csv")
    shards = read("shards.csv")
    columns = read("source_columns.csv")
    mapping = read("sql_entity_map.csv")
    result = {}
    for family, expected in PROFILES.items():
        files = [r for r in profiles if r["store"] == family]
        if sorted(int(r["ordinal"]) for r in files) != list(range(1, sum(expected.values()) + 1)):
            raise ValueError("missing or duplicate source ordinal")
        if any(
            (r["sidecar"], r["changed_during_read"], r["status"]) != ("0", "0", "read_only") for r in files
        ):
            raise ValueError("unverified inventory")
        sizes = Counter(int(r["tables"]) for r in files)
        if sizes != expected:
            raise ValueError("unexpected table distribution")
        source_tables = [r for r in shards if r["family"] == family]
        if sorted(r["table"] for r in source_tables) != sorted(COLUMNS[family]):
            raise ValueError("missing or duplicate source table")
        counts = {}
        for row in source_tables:
            table = row["table"]
            names = COLUMNS[family][table]
            keys = names[: KEY_SIZE.get(table, 1)]
            if row["columns"] != ",".join(c + ("*" if c in keys else "") for c in names):
                raise ValueError("baseline column or key mismatch")
            observed = [
                (c["field"], c["declared_type"], c["nullable"], c["attributes"])
                for c in columns
                if c["store"] == family and c["entity"] == table
            ]
            if observed != [
                (
                    c,
                    _kind(table, c),
                    "YES" if (table, c) in NULLABLE else "NO",
                    "PK" + str(i + 1) if c in keys else "",
                )
                for i, c in enumerate(names)
            ]:
                raise ValueError("baseline field mapping mismatch")
            links = [
                (m["target_key"], m["rows_seen"])
                for m in mapping
                if m["source"] == family and m["entity"] == table
            ]
            if links != [(",".join((SCOPES[family], *keys)), row["rows"])]:
                raise ValueError("baseline scoped key or row count mismatch")
            counts[table] = {"files": int(row["files"]), "rows": int(row["rows"])}
        if sum(c["files"] for c in counts.values()) != sum(int(f["tables"]) for f in files):
            raise ValueError("inventory table totals differ")
        result[family] = dict(
            files=len(files),
            empty=sizes[0],
            bytes=sum(int(r["bytes"]) for r in files),
            tables=counts,
            rows=sum(c["rows"] for c in counts.values()),
        )
    return result


def verify_coverage(shards, inventory: dict):
    """Consume one shard at a time and fail if any namespace or table count drifts.

    A caller can stream shards through its own import/checkpoint code. Success
    here verifies aggregate coverage only, not individual player identities.
    """
    scopes = {family: set() for family in inventory}
    empty = Counter()
    files, rows = Counter(), Counter()
    for shard in shards:
        family = shard.family
        if family not in scopes or shard.scope_key in scopes[family]:
            raise ValueError("unexpected or duplicate partition")
        scopes[family].add(shard.scope_key)
        empty[family] += int(not shard.tables)
        for name, data in shard.tables.items():
            if name not in inventory[family]["tables"]:
                raise ValueError("unexpected partition table")
            if any(row[0] != shard.scope_key for row in data):
                raise ValueError("row assigned to wrong partition")
            files[family, name] += 1
            rows[family, name] += len(data)
    for family, expected in inventory.items():
        if len(scopes[family]) != expected["files"] or empty[family] != expected["empty"]:
            raise ValueError("partition count mismatch")
        for name, counts in expected["tables"].items():
            if (files[family, name], rows[family, name]) != (counts["files"], counts["rows"]):
                raise ValueError("partition table or row count mismatch")
