"""Map offline SQL row exports. The source is a canonical export, never a live connection."""

from collections import defaultdict
import base64
import datetime as dt
from decimal import Decimal
from hashlib import sha256
import json
import math
import unicodedata

from .db import transaction


def unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate source field")
    return values


def document(rows, ref, value):
    """Use ordered array paths and explicit empty containers, numbers and SQL-vs-document nulls."""

    def walk(path, item):
        text = number = flag = None
        if item is None:
            kind = "null"
        elif isinstance(item, bool):
            kind = "bool"
            flag = item
        elif isinstance(item, str):
            kind = "text"
            text = item
        elif isinstance(item, (int, Decimal, float)):
            if not math.isfinite(item):
                raise ValueError("invalid number")
            kind = "number"
            number = str(item)
        elif isinstance(item, dict):
            kind = "object"
        elif isinstance(item, list):
            kind = "array"
        else:
            raise ValueError("invalid document")
        rows.append((ref, path, kind, text, number, flag))
        if kind in ("array", "object"):
            for key, child in enumerate(item) if kind == "array" else item.items():
                walk(path + "/" + str(key).replace("~", "~0").replace("/", "~1"), child)

    walk("", value)
    return ref


def parse(value):
    return json.loads(value, object_pairs_hook=unique, parse_float=Decimal)


def convert(kind, value):
    if value is None:
        return None
    if kind == "timestamp without time zone":
        stamp = dt.datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            raise ValueError("expected MySQL local DATETIME, UTC+08")
        return stamp
    if kind in ("integer", "bigint", "numeric"):
        if isinstance(value, bool) or str(int(value)) != str(value):
            raise ValueError("inexact integer")
        return int(value)
    if not isinstance(value, str):
        raise ValueError("invalid text or binary field")
    if kind == "bytea":
        return base64.b64decode(value, validate=True)
    return value


def layout(engine, table):
    if table not in engine.tables:
        raise ValueError("unknown domain relation")
    with transaction(engine.conn, engine.domain, "loader") as cur:
        cur.execute(
            """SELECT column_name,data_type FROM information_schema.columns
                WHERE table_schema=%s AND table_name=%s AND ordinal_position>2 ORDER BY ordinal_position""",
            (engine.domain, table),
        )
        return list(cur)


def folded(s):
    # Candidate collision detector only. A match must never create a new association.
    return "".join(
        c for c in unicodedata.normalize("NFKD", s.rstrip(" ").casefold()) if not unicodedata.combining(c)
    )


def prepare(engine, table, lines):
    columns = layout(engine, table)
    results = {"export_line": [], "document_node": [], table: []}
    issues = []
    seen = defaultdict(set)
    for i, raw in enumerate(lines):
        if not isinstance(raw, bytes):
            raise ValueError("expected one unmodified export line in bytes")
        src = parse(raw)
        if not isinstance(src, dict) or set(src) != {name.removesuffix("_document") for name, _ in columns}:
            raise ValueError("source schema mismatch")
        results["export_line"].append((table, i, sha256(raw).hexdigest(), raw))
        row = []
        for name, kind in columns:
            key = name.removesuffix("_document")
            value = src[key]
            if value is not None and key != name:
                # Native MySQL JSON columns arrive decoded, TEXT exports are still strings.
                obj = value if key in ("payload", "sql_backup") else parse(value)
                value = document(results["document_node"], f"{table}/{i}/{key}", obj)
            if (table, key) in {
                ("web_user_accounts", "username"),
                ("web_user_accounts", "email"),
                ("web_taiko_bindings", "taiko_id"),
            }:
                normalized = folded(value)
                if normalized in seen[key]:
                    issues.append(("collation_candidate", f"{key}/{i}"))
                seen[key].add(normalized)
            row.append(convert(kind, value))
        results[table].append(tuple(row))
    return results, issues


SCORE_SQL = (
    "public_score_tokens",
    "taiko_hiroba_binding_operations",
    "taiko_source_lifecycle",
    "web_song_locks",
)


def import_export(engine, table, lines):
    if not table.startswith(("taiko_", "web_", "public_score_")) or table not in engine.tables:
        raise ValueError("unsupported source")
    rows, issues = prepare(engine, table, lines)
    return engine.load("sql/" + table, rows, issues)


def import_shard(engine, shard, *, lines_only=False):
    from .shards import COLUMNS

    family = shard.family
    if engine.domain != {"portfolio": "portfolio", "practice": "score"}[family]:
        raise ValueError("wrong domain")
    scope = shard.scope_key
    rows = {
        "shard": [(scope, shard.source_sha256, shard.digest, len(shard.tables))],
        "shard_table": [],
        "export_line": [],
        "document_node": [],
    }
    for table, data in shard.tables.items():
        target = ("evidence_" if family == "practice" else "") + table
        rows[target] = []
        rows["shard_table"].append((scope, table, len(data)))
        columns = layout(engine, target)[2:]
        if tuple(k.removesuffix("_document") for k, _ in columns) != COLUMNS[family][table]:
            raise ValueError("unexpected column order")
        for owner, rowid, *fields in data:
            if owner != scope:
                raise ValueError("shard scope mismatch")
            raw = json.dumps([rowid, *fields], ensure_ascii=False, separators=(",", ":")).encode()
            rows["export_line"].append((table, rowid, sha256(raw).hexdigest(), raw))
            # Promotion verifies and parses these exact bytes into live JSONB. Avoid
            # a second expanded scalar tree for large recommendation documents.
            if lines_only:
                if family != 'portfolio':
                    raise ValueError('compact input restricted to portfolio')
                continue
            values = [scope, rowid]
            for (name, _), value in zip(columns, fields, strict=True):
                if name.endswith("_document") and value is not None:
                    value = document(rows["document_node"], f"{table}/{rowid}/{name}", parse(value))
                values.append(value)
            rows[target].append(tuple(values))
    return engine.load(family + "/" + sha256(scope.encode()).hexdigest(), rows)
