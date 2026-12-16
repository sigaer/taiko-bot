"""Versioned worker inputs. Locators are opaque logical keys, never opened at runtime."""

import gzip
import json
from hashlib import sha256
from pathlib import Path
from .runtime import run_id, session, activate


def _locator(path):
    return sha256(str(Path(path).absolute()).encode()).hexdigest()


def _decode(kind, raw):
    from .score import _unique_object

    def parse(data):
        return json.loads(data, object_pairs_hook=_unique_object)

    if kind == "document":
        return raw, [parse(raw)]
    data = gzip.decompress(raw)
    lines = data.splitlines(keepends=True)
    rows = [parse(line) for line in lines]
    if kind == "sequence":
        return data, rows
    from taiko_bot.portfolio.catalog_structure import SCHEMA
    from taiko_bot.portfolio.catalog_material import authority_errors

    if kind != "index" or len(rows) < 2 or rows[0].get("schema") != SCHEMA or authority_errors(rows[0]):
        raise ValueError("invalid index header")
    ids = {r["id"] for r in rows[1:-1]}
    if (
        len(ids) != len(rows) - 2
        or rows[0]["count"] != len(ids)
        or sha256(b"".join(lines[1:-1])).hexdigest() != rows[-1]["dataHash"]
    ):
        raise ValueError("invalid index contents")
    return data, rows[:-1]


def seed(conn, run, materials):
    from .engine import copy_rows
    from .db import SQL, install, transaction

    install(conn, "compute", SQL / "compute.sql")
    activate(conn, "compute", run)
    with transaction(conn, "compute", "loader") as cur:
        for path, (kind, raw) in materials.items():
            data, rows = _decode(kind, raw)
            prefix = (run, _locator(path))
            expected = kind, sha256(data).hexdigest(), len(data), len(rows)
            cur.execute(
                "INSERT INTO compute.input_revision VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (*prefix, *expected),
            )
            if cur.rowcount:
                copy_rows(
                    cur,
                    "compute.input_row",
                    prefix,
                    (
                        (
                            i,
                            row.get("canonicalChartId", row.get("id")) if isinstance(row, dict) else None,
                            json.dumps(row, ensure_ascii=False, allow_nan=False),
                        )
                        for i, row in enumerate(rows)
                    ),
                )
            cur.execute(
                "SELECT format,digest,byte_size,rows FROM compute.input_revision WHERE run_id=%s AND locator=%s",
                prefix,
            )
            if cur.fetchone() != expected:
                raise ValueError("immutable input changed")
            cur.execute(
                "SELECT attributes FROM compute.input_row WHERE run_id=%s AND locator=%s ORDER BY ordinal",
                prefix,
            )
            if [r[0] for r in cur] != rows:
                raise ValueError("worker input readback mismatch")


def _version(cur, path):
    cur.execute(
        "SELECT format,digest,rows FROM compute.input_revision WHERE run_id=%s AND locator=%s",
        (run_id(), _locator(path)),
    )
    row = cur.fetchone()
    if not row:
        raise FileNotFoundError("unregistered compute input")
    return row


def stamp(path):
    with session("compute", readonly=True) as cur:
        return run_id(), _locator(path), _version(cur, path)[1]


def _read(path, kind):
    with session("compute", readonly=True) as cur:
        actual, _, count = _version(cur, path)
        if actual != kind:
            raise ValueError("incorrect input kind")
        cur.execute(
            "SELECT attributes FROM compute.input_row WHERE run_id=%s AND locator=%s ORDER BY ordinal",
            (run_id(), _locator(path)),
        )
        if cur.rowcount != count:
            raise ValueError("incomplete compute revision")
        # psycopg2 has buffered all rows in this unnamed cursor. End the
        # read-only snapshot before JSON decoding, without a second text copy.
        cur.connection.commit()
        return [r[0] for r in cur]


def document(path):
    return _read(path, "document")[0]


def index(path):
    header, *rows = _read(path, "index")
    return header, {row["id"]: row for row in rows}


def rhythm_bindings(path):
    """Read just the seed fields used to validate the active index's rhythm evidence."""
    with session("compute", readonly=True) as cur:
        kind, _, count = _version(cur, path)
        if kind != "index":
            raise ValueError("incorrect input kind")
        cur.execute("""
            SELECT CASE WHEN ordinal=0 THEN attributes END,
                   x.id, x."sourceHash", x.course, x.stars, x.notes
              FROM compute.input_row,
                   LATERAL jsonb_to_record(attributes) AS x(
                       id jsonb, "sourceHash" jsonb, course jsonb, stars jsonb, notes jsonb)
             WHERE run_id=%s AND locator=%s ORDER BY ordinal
        """, (run_id(), _locator(path)))
        if not count or cur.rowcount != count:
            raise ValueError("incomplete compute revision")
        header = cur.fetchone()[0]
        rows = {cid: dict(sourceHash=source, course=course, stars=stars, notes=notes)
                for _, cid, source, course, stars, notes in cur}
    return header, rows


def sequences(path):
    if run_id():
        yield from _read(path, "sequence")
        return
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                continue
