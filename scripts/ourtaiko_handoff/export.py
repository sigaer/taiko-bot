"""Export the current OurTaiko handoff bundle from da2_slim only."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import psycopg2

METRICS = ("high_score", "good_cnt", "ok_cnt", "ng_cnt", "combo_cnt", "pound_cnt",
           "best_score_rank", "stage_cnt", "clear_cnt", "full_combo_cnt", "dondaful_combo_cnt")
FILES = ("song.jsonl", "chart.jsonl", "song_external_id.jsonl",
         "score_source.jsonl", "chart_score.jsonl", "owners.json")


def _json(value):
    def default(item):
        if isinstance(item, Decimal):
            return float(item)
        raise TypeError(type(item).__name__)

    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), sort_keys=True, default=default) + "\n"


def owners(path):
    """Read an explicit source_id -> OurTaiko user id map from CSV or JSON."""
    raw = Path(path).read_text(encoding="utf-8-sig")
    if Path(path).suffix.lower() == ".json":
        values = json.loads(raw)
        if not isinstance(values, list):
            raise ValueError("owner map must be a list")
        rows = values
    else:
        rows = list(csv.DictReader(raw.splitlines()))
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("owner map rows must be objects")
        source = row.get("source_id")
        user = row.get("ourtaiko_user_id")
        if (not isinstance(source, str) or not source or not isinstance(user, str) or not user
                or source in result):
            raise ValueError("invalid or duplicate owner mapping")
        result[source] = {"source_id": source, "ourtaiko_user_id": user}
    return [result[key] for key in sorted(result)]


def source_extra(extra):
    """Allowlist only source attributes safe for the handoff projection."""
    if not isinstance(extra, dict):
        return {}
    value = {}
    if isinstance(extra.get("writer_source"), str) and extra["writer_source"]:
        value["writer_source"] = extra["writer_source"]
    return value


class Writer:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.handles = {}
        self.files = {}
        for name in FILES:
            if name == "owners.json":
                continue
            path = self.directory / name
            handle = open(path, "w", encoding="utf-8", newline="\n")
            os.chmod(path, 0o600)
            self.handles[name] = handle
            digest = hashlib.sha256()
            self.files[name] = {"handle": handle, "digest": digest, "rows": 0, "bytes": 0}

    def line(self, name, value):
        text = _json(value)
        raw = text.encode("utf-8")
        self.handles[name].write(text)
        self.files[name]["digest"].update(raw)
        self.files[name]["bytes"] += len(raw)
        self.files[name]["rows"] += 1

    def write_owners(self, rows):
        if rows is None:
            return None
        path = self.directory / "owners.json"
        raw = _json(rows).encode("utf-8")
        path.write_bytes(raw)
        path.chmod(0o600)
        return {"rows": len(rows), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    def finish(self):
        for name, handle in self.handles.items():
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
        return {
            name: {"rows": info["rows"], "bytes": info["bytes"], "sha256": info["digest"].hexdigest()}
            for name, info in self.files.items()
        }


def export(conn, target, owner_rows):
    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SET LOCAL statement_timeout='300s'; SET LOCAL lock_timeout='1s'")
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone() != ("on",):
            raise ValueError("source transaction is not read-only")
        directory = Path(target)
        temp = Path(tempfile.mkdtemp(prefix=".ourtaiko-export-", dir=directory.parent))
        writer = Writer(temp)
        try:
            cur.execute("SELECT id,title,title_jp,extra FROM da2_slim.song ORDER BY id")
            for sid, title, title_jp, extra in cur:
                writer.line("song.jsonl", {
                    "id": sid, "title": title, "title_jp": title_jp, "extra": extra or {},
                })
            cur.execute(
                "SELECT id,song_id,course,side,stars,notes,rating_constant,extra "
                "FROM da2_slim.chart ORDER BY id"
            )
            for chart_id, song_id, course, side, stars, notes, rating, extra in cur:
                writer.line("chart.jsonl", {
                    "id": chart_id, "song_id": song_id, "course": course, "side": side,
                    "stars": stars, "notes": notes, "rating_constant": rating, "extra": extra or {},
                })
            cur.execute(
                "SELECT namespace,external_id,song_id FROM da2_slim.song_external_id "
                "ORDER BY namespace,external_id"
            )
            for namespace, external_id, song_id in cur:
                writer.line("song_external_id.jsonl", {
                    "namespace": namespace, "external_id": external_id, "song_id": song_id,
                })
            counts = {"source_kinds": Counter(), "source_regions": Counter()}
            if owner_rows:
                ids = [row["source_id"] for row in owner_rows]
                cur.execute(
                    "SELECT id,kind,region,extra FROM da2_slim.score_source WHERE id=ANY(%s)",
                    (ids,),
                )
                sources = {row[0]: row for row in cur}
                missing = [sid for sid in ids if sid not in sources
                           or (sources[sid][3] or {}).get("current_present") is not True]
                if missing:
                    raise ValueError("mapped source has no current state: " + ",".join(sorted(missing)[:20]))
                for sid in sorted(ids):
                    _, kind, region, extra = sources[sid]
                    counts["source_kinds"][kind] += 1
                    counts["source_regions"][region] += 1
                    writer.line("score_source.jsonl", {
                        "id": sid, "kind": kind, "region": region, "extra": source_extra(extra),
                    })
                columns = ",".join(METRICS)
                score_cursor = conn.cursor(name="ourtaiko_handoff_scores")
                score_cursor.itersize = 1000
                score_cursor.execute(
                    f"SELECT source_id,chart_id,{columns},extra FROM da2_slim.chart_score "
                    "WHERE source_id=ANY(%s) ORDER BY source_id,chart_id",
                    (ids,),
                )
                for row in score_cursor:
                    source_id, chart_id, *rest = row
                    extra = rest[-1]
                    values = rest[:-1]
                    writer.line("chart_score.jsonl", {
                        "source_id": source_id, "chart_id": chart_id,
                        **dict(zip(METRICS, values)), "extra": extra or {},
                    })
                score_cursor.close()
                # Verify all mapped sources have complete current rows before publishing.
                cur.execute(
                    "SELECT count(*) FROM da2_slim.score_source WHERE id=ANY(%s) "
                    "AND extra->>'current_present'='true'", (ids,)
                )
                if cur.fetchone()[0] != len(ids):
                    raise ValueError("mapped source set changed during export")
            files = writer.finish()
            owner_file = writer.write_owners(owner_rows if owner_rows else None)
            manifest = {
                "format": "ourtaiko-current-v1",
                "format_version": 1,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "files": files,
                "counts": {
                    "song": files["song.jsonl"]["rows"],
                    "chart": files["chart.jsonl"]["rows"],
                    "song_external_id": files["song_external_id.jsonl"]["rows"],
                    "score_source": files["score_source.jsonl"]["rows"],
                    "chart_score": files["chart_score.jsonl"]["rows"],
                },
                "catalog_only": not bool(owner_rows),
                "user_mapping": {
                    "file": "owners.json" if owner_file else None,
                    "mapped_sources": len(owner_rows) if owner_rows else 0,
                    "source_kinds": dict(counts["source_kinds"]),
                    "source_regions": dict(counts["source_regions"]),
                },
                "errors": 0,
            }
            if owner_file:
                manifest["files"]["owners.json"] = owner_file
            path = temp / "manifest.json"
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
                            encoding="utf-8")
            path.chmod(0o600)
            os.rename(temp, directory)
            return manifest
        except BaseException:
            for handle in writer.handles.values():
                try:
                    handle.close()
                except Exception:
                    pass
            import shutil
            shutil.rmtree(temp, ignore_errors=True)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-service", required=True,
                        help="libpq service name for the read-only DA2 source")
    parser.add_argument("--owners", type=Path, help="explicit source_id -> OurTaiko user id CSV/JSON")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists():
        parser.error("output already exists")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mapping = owners(args.owners) if args.owners else None
    conn = psycopg2.connect(service=args.source_service,
                            application_name="ourtaiko-handoff-export",
                            connect_timeout=10)
    try:
        manifest = export(conn, output, mapping)
    finally:
        conn.close()
    print(json.dumps({
        "output": str(output), "counts": manifest["counts"],
        "catalog_only": manifest["catalog_only"], "errors": manifest["errors"],
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
