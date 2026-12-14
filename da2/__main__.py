"""Isolated rehearsal CLI. Only pass approved offline exports and synthetic fixtures."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from .db import SQL, install, laboratory, transaction
from .engine import Engine
from .relations import SCORE_SQL, import_export
from .score_repo import import_source, import_deleted
from .snapshot import Snapshot, sources, deleted


def offline(root):
    path = root.resolve(strict=True)
    if not path.is_dir() or path.is_relative_to("/home/sigaer/taiko"):
        raise ValueError("offline fixtures only")
    return path


def report(engine):
    with transaction(engine.conn, engine.domain, "loader") as cur:
        cur.execute(
            f"""SELECT status,count(*),sum(expected_count),sum(imported_count),sum(difference_count)
                     FROM {engine.domain}.partition WHERE run_id=%s GROUP BY status""",
            (engine.run,),
        )
        return dict(
            run=engine.run,
            domain=engine.domain,
            partitions={
                r[0]: dict(zip(("count", "expected", "imported", "differences"), map(int, r[1:])))
                for r in cur
            },
        )


def score(engine, root):
    initial = sources(root)
    for sid in initial:
        try:
            import_source(engine, Snapshot(root, sid))
        except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
            # No source names or raw exception messages in reports.
            key = "score/" + sha256(sid.encode()).hexdigest()
            engine.block(key, "invalid_snapshot_" + type(exc).__name__)
    if initial != sources(root):
        engine.block("source-set", "snapshot_changed")
    for name, files in deleted(root):
        import_deleted(engine, name, files)


def sql_export(engine, root, tables):
    expected = {t + ".jsonl" for t in tables}
    if {p.name for p in root.iterdir()} != expected:
        raise ValueError("one export per table required, including empty tables")
    for table in tables:
        path = root / (table + ".jsonl")
        if path.is_symlink() or not path.is_file():
            raise ValueError("plain export files required")
        try:
            with path.open("rb") as rows:
                import_export(engine, table, rows)
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            engine.block("sql/" + table, "invalid_export_" + type(exc).__name__)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("publication", "score", "identity", "product"))
    parser.add_argument("snapshot", help="immutable source snapshot identifier")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    root = offline(args.directory)
    domain = "score" if args.kind == "publication" else args.kind
    with laboratory() as conn:
        if domain == "score":
            install(conn, domain, SQL / "score.sql")
            tables = SCORE_SQL
        else:
            from da2_identity import IDENTITY, PRODUCT, setup

            setup(conn, domain)
            tables = IDENTITY if domain == "identity" else PRODUCT
        if domain in ("identity", "product"):
            engine = Engine(conn, domain, "viewer-offline", args.snapshot, "viewer-v1")
        else:
            engine = Engine(conn, domain, "offline-" + args.kind, args.snapshot, "da2-1")
        if args.kind == "publication":
            score(engine, root)
        else:
            sql_export(engine, root, tables)
        result = report(engine)
        print(json.dumps(result, sort_keys=True))
        if set(result["partitions"]) != {"verified"}:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
