"""Produce only the existing Viewer allowlist with per-window pseudonyms. Never grant access."""
import json
import os
from pathlib import Path

from collect import connect, now, mysql
from policy import require, digest


def project():
    from da2_identity.archived_fields import FIELDS
    from da2_mapping import COLUMNS, _taggers, inspect

    started = now()
    data = {}
    with connect("viewer") as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        try:
            for table, fields in FIELDS.items():
                names = [name for name, _ in fields]
                require(all(n.isidentifier() for n in [table, *names]), "unsafe identifier")
                columns = ",".join(f"`{n}`" for n in names)
                cur.execute(f"SELECT {columns} FROM taiko.`{table}`")
                data[table] = [dict(zip(names, (str(v) if v is not None else None for v in row)))
                               for row in cur]
        finally:
            db.rollback()
    tags = _taggers()
    stats, cases = inspect({k: data[k] for k in COLUMNS}, taggers=tags)
    tag, qq = tags

    def cast(kind, v):
        if v is None or not kind:
            return v
        if kind == "i":
            return int(v)
        if kind == "qq":
            return qq(v) or tag("non-qq", v)
        return tag(kind, v)

    rows = {table: [[i, *(cast(t, row[k]) for k, t in FIELDS[table])] for i, row in enumerate(records)]
            for table, records in data.items()}
    return dict(started=started, ended=now(), identity=stats, cases=cases, rows=rows)


def transfer(apply):
    from da2_identity.archive_links import links
    from da2_identity.archived_fields import GROUPS, FIELDS
    from da2.db import laboratory, transaction
    from da2.engine import Engine

    socket = Path(os.environ["DA2_TEST_SOCKET"])
    require(socket.parent == Path("/var/tmp") and socket.name.startswith("da2-window-lab.")
            and socket.resolve(strict=True) == socket and not socket.stat().st_mode & 0o077
            and os.environ["DA2_TEST_DB"] == "da2_offline_test", "private window lab required")
    if not apply:
        print("dry-run: 28 allowlisted tables, private archive only, no credentials, authorizations or replay")
        return
    from collect import check
    check()
    root = Path("/root/da2-window-20261214")
    require(root.resolve(strict=True) == root and root.stat().st_uid == 0 and
            root.stat().st_mode & 0o077 == 0, "private workspace")
    path = root / "viewer-restricted.json"
    with laboratory() as db:
        if not path.exists():
            reference = json.loads((root / "cut-1.jsonl").read_text().splitlines()[0])["MySQL"]
            baseline = {k: v["sha256"] for k, v in reference["domains"].items()}
            batch = project()
            require(baseline == {k: v["sha256"] for k, v in mysql()["domains"].items()}, "MySQL drift")
            batch["source"] = baseline
            raw = json.dumps(batch, sort_keys=True).encode()
            with path.open("xb") as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            (root / "viewer-restricted.sha256").write_text(digest(raw))
        raw = path.read_bytes()
        require(digest(raw) == (root / "viewer-restricted.sha256").read_text(), "projection drift")
        batch = json.loads(raw)
        require(set(batch["rows"]) == set(FIELDS), "incomplete archive")
        engine = Engine(db, "archive", "viewer-offline-redacted", digest(raw), "allowlist-1")
        summary = {k: batch[k] for k in ("started", "ended", "identity")}
        summary.update(run=engine.run, sha256=digest(raw), groups={})
        for domain, tables in GROUPS.items():
            count = 0
            for table in tables:
                rows = [tuple(row) for row in batch["rows"][table]]
                require(engine.load(table, {table: rows}) == "verified", "unverified table " + table)
                count += len(rows)
            summary["groups"][domain] = dict(tables=len(tables), verified=count)
        with transaction(db, "archive", "loader") as cur:
            summary["relations"] = links(cur, engine.run)
        print(json.dumps(summary))
