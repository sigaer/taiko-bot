"""Apply an OurTaiko current handoff bundle transactionally.

No batch table is created.  The five exported files are loaded into temporary
staging tables of one target transaction, mapped to target songs through the
target's explicit song_external_id table, and merged by stable identities.
Any missing or ambiguous mapping aborts the entire import and is reported.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
from pathlib import Path

import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, execute_values

from .export import METRICS

REQUIRED = ("song", "chart", "song_external_id", "score_source", "source_owner", "chart_score")


def _write(path, value, mode=0o600):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name("." + path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    temporary.chmod(mode)
    temporary.replace(path)


def _jsonl(path, digest, expected_rows, expected_bytes):
    rows = 0
    total = 0
    with open(path, "rb") as stream:
        for line in stream:
            if not line.endswith(b"\n") or not line.strip():
                raise ValueError(f"invalid JSONL line in {path.name}")
            total += len(line)
            digest.update(line)
            rows += 1
            if expected_rows is not None and rows > expected_rows:
                raise ValueError(f"too many rows in {path.name}")
            yield json.loads(line)
    if expected_rows is not None and rows != expected_rows:
        raise ValueError(f"row count mismatch in {path.name}")
    if expected_bytes is not None and total != expected_bytes:
        raise ValueError(f"byte count mismatch in {path.name}")


def _load(conn, cur, bundle):
    manifest_path = Path(bundle) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "ourtaiko-current-v1" or manifest.get("format_version") != 1:
        raise ValueError("unsupported handoff bundle format")
    if manifest.get("errors") != 0:
        raise ValueError("bundle declares export errors")
    files = manifest.get("files") or {}
    cur.execute(
        """CREATE TEMP TABLE stg_song (
             id bigint PRIMARY KEY, title text NOT NULL, title_jp text, extra jsonb NOT NULL
           ) ON COMMIT DROP;
           CREATE TEMP TABLE stg_chart (
             id bigint PRIMARY KEY, song_id bigint NOT NULL, course smallint NOT NULL,
             side text NOT NULL, stars smallint NOT NULL, notes integer,
             rating_constant numeric, extra jsonb NOT NULL
           ) ON COMMIT DROP;
           CREATE TEMP TABLE stg_song_external_id (
             namespace text NOT NULL, external_id text NOT NULL, song_id bigint NOT NULL
           ) ON COMMIT DROP;
           CREATE TEMP TABLE stg_score_source (
             id text PRIMARY KEY, kind text NOT NULL, region text NOT NULL, extra jsonb NOT NULL
           ) ON COMMIT DROP;
           CREATE TEMP TABLE stg_chart_score (
             source_id text NOT NULL, chart_id bigint NOT NULL,
             high_score bigint, good_cnt bigint, ok_cnt bigint, ng_cnt bigint,
             combo_cnt bigint, pound_cnt bigint, best_score_rank bigint,
             stage_cnt bigint, clear_cnt bigint, full_combo_cnt bigint,
             dondaful_combo_cnt bigint, extra jsonb NOT NULL
           ) ON COMMIT DROP;
           CREATE TEMP TABLE stg_owner (
             source_id text PRIMARY KEY, ourtaiko_user_id text NOT NULL
           ) ON COMMIT DROP"""
    )
    specs = {
        "song.jsonl": "song", "chart.jsonl": "chart",
        "song_external_id.jsonl": "song_external_id",
        "score_source.jsonl": "score_source", "chart_score.jsonl": "chart_score",
    }
    for filename, table in specs.items():
        info = files.get(filename)
        if not info:
            raise ValueError(f"missing bundle file {filename}")
        digest = hashlib.sha256()
        rows = []
        columns = {
            "song": "id,title,title_jp,extra",
            "chart": "id,song_id,course,side,stars,notes,rating_constant,extra",
            "song_external_id": "namespace,external_id,song_id",
            "score_source": "id,kind,region,extra",
            "chart_score": "source_id,chart_id," + ",".join(METRICS) + ",extra",
        }[table]
        for item in _jsonl(Path(bundle) / filename, digest, info.get("rows"), info.get("bytes")):
            if table == "song":
                rows.append((int(item["id"]), item["title"], item.get("title_jp"), Json(item.get("extra") or {})))
            elif table == "chart":
                rows.append((int(item["id"]), int(item["song_id"]), int(item["course"]), item["side"],
                             int(item["stars"]), item.get("notes"), item.get("rating_constant"),
                             Json(item.get("extra") or {})))
            elif table == "song_external_id":
                rows.append((item["namespace"], item["external_id"], int(item["song_id"])))
            elif table == "score_source":
                rows.append((item["id"], item["kind"], item["region"], Json(item.get("extra") or {})))
            else:
                rows.append((item["source_id"], int(item["chart_id"]),
                             *[item.get(name) for name in METRICS], Json(item.get("extra") or {})))
            if len(rows) >= 1000:
                execute_values(cur, f"INSERT INTO stg_{table} ({columns}) VALUES %s", rows, page_size=1000)
                rows.clear()
        if rows:
            execute_values(cur, f"INSERT INTO stg_{table} ({columns}) VALUES %s", rows, page_size=1000)
        if digest.hexdigest() != info.get("sha256"):
            raise ValueError(f"sha256 mismatch in {filename}")
    owner_info = files.get("owners.json")
    if owner_info:
        owner_path = Path(bundle) / "owners.json"
        raw = owner_path.read_bytes()
        if len(raw) != owner_info.get("bytes") or hashlib.sha256(raw).hexdigest() != owner_info.get("sha256"):
            raise ValueError("owners.json digest mismatch")
        values = json.loads(raw)
        if not isinstance(values, list) or len(values) != owner_info.get("rows"):
            raise ValueError("owners.json row count mismatch")
        execute_values(
            cur, "INSERT INTO stg_owner(source_id,ourtaiko_user_id) VALUES %s",
            [(item["source_id"], item["ourtaiko_user_id"]) for item in values], page_size=1000,
        )
    elif manifest.get("user_mapping", {}).get("mapped_sources"):
        raise ValueError("manifest declares mapped sources without owners.json")
    return manifest


def _skip_source_songs(cur, skip_ids):
    """Remove explicitly skipped source songs and every dependent staged row."""
    skip_ids = sorted(set(skip_ids))
    if not skip_ids:
        return {"song": 0, "chart": 0, "song_external_id": 0, "chart_score": 0, "ids": []}
    cur.execute("SELECT id FROM stg_song WHERE id=ANY(%s) ORDER BY id", (skip_ids,))
    found = [row[0] for row in cur.fetchall()]
    if found != skip_ids:
        raise ValueError("unknown skip source songs: " +
                         ",".join(map(str, sorted(set(skip_ids) - set(found)))))
    counts = {"song": len(skip_ids), "ids": skip_ids}
    cur.execute(
        "DELETE FROM stg_chart_score WHERE chart_id IN "
        "(SELECT id FROM stg_chart WHERE song_id=ANY(%s))", (skip_ids,))
    counts["chart_score"] = cur.rowcount
    cur.execute("DELETE FROM stg_chart WHERE song_id=ANY(%s)", (skip_ids,))
    counts["chart"] = cur.rowcount
    cur.execute("DELETE FROM stg_song_external_id WHERE song_id=ANY(%s)", (skip_ids,))
    counts["song_external_id"] = cur.rowcount
    cur.execute("DELETE FROM stg_song WHERE id=ANY(%s)", (skip_ids,))
    return counts


def _issues(cur, target):
    def table(name):
        return sql.SQL("{}.{}").format(sql.Identifier(target), sql.Identifier(name))

    issues = []
    cur.execute(
        """SELECT s.id,e.namespace,e.external_id FROM stg_song s
           LEFT JOIN stg_song_external_id e ON e.song_id=s.id
           WHERE e.external_id IS NULL ORDER BY s.id"""
    )
    for sid, _, _ in cur.fetchall():
        issues.append({"table": "song", "key": str(sid), "reason": "no_external_identity"})
    cur.execute(
        sql.SQL("""SELECT e.song_id, array_agg(DISTINCT m.song_id ORDER BY m.song_id)
            FROM stg_song_external_id e
            JOIN {} m USING(namespace,external_id)
            GROUP BY e.song_id""").format(table("song_external_id"))
    )
    mapped = {}
    for source_song, target_songs in cur.fetchall():
        if len(target_songs) == 1:
            mapped[source_song] = target_songs[0]
        else:
            issues.append({
                "table": "song", "key": str(source_song), "reason": "ambiguous_target_song",
                "target_song_ids": list(target_songs),
            })
    cur.execute("SELECT id FROM stg_song ORDER BY id")
    for (sid,) in cur.fetchall():
        if sid not in mapped and not any(item["table"] == "song" and item["key"] == str(sid) for item in issues):
            issues.append({"table": "song", "key": str(sid), "reason": "unmatched_target_song"})
    by_target = {}
    for source_song, target_song in mapped.items():
        by_target.setdefault(target_song, []).append(source_song)
    for target_song, sources in sorted(by_target.items()):
        if len(sources) > 1:
            issues.append({
                "table": "song", "key": ",".join(map(str, sorted(sources))),
                "reason": "multiple_source_songs_map_to_one_target",
                "target_song_id": target_song,
            })
    cur.execute(sql.SQL(
        "SELECT c.id,c.song_id,m.target_song_id FROM stg_chart c "
        "LEFT JOIN (SELECT e.song_id,min(m.song_id) target_song_id FROM stg_song_external_id e "
        "JOIN {} m USING(namespace,external_id) GROUP BY e.song_id HAVING count(DISTINCT m.song_id)=1) m "
        "ON m.song_id=c.song_id WHERE m.target_song_id IS NULL ORDER BY c.id, c.song_id"
    ).format(table("song_external_id")))
    for chart_id, song_id, _ in cur.fetchall():
        if song_id in mapped:
            continue
        issues.append({"table": "chart", "key": str(chart_id), "reason": "unmatched_target_song",
                       "source_song_id": song_id})
    cur.execute(
        sql.SQL("""SELECT r.target_song_id,c.course,c.side,array_agg(c.id ORDER BY c.id)
            FROM stg_chart c JOIN (
              SELECT e.song_id,min(m.song_id) target_song_id FROM stg_song_external_id e
              JOIN {} m USING(namespace,external_id)
              GROUP BY e.song_id HAVING count(DISTINCT m.song_id)=1
            ) r ON r.song_id=c.song_id
            GROUP BY r.target_song_id,c.course,c.side HAVING count(*)>1"""
        ).format(table("song_external_id"))
    )
    for target_song, course, side, chart_ids in cur.fetchall():
        issues.append({
            "table": "chart", "key": ",".join(map(str, chart_ids)),
            "reason": "ambiguous_target_chart", "target_song_id": target_song,
            "course": course, "side": side,
        })
    cur.execute(
        "SELECT s.id FROM stg_score_source s LEFT JOIN stg_owner o ON o.source_id=s.id "
        "WHERE o.source_id IS NULL ORDER BY s.id"
    )
    for (source_id,) in cur.fetchall():
        issues.append({"table": "score_source", "key": source_id, "reason": "missing_user_mapping"})
    cur.execute(
        "SELECT o.source_id FROM stg_owner o LEFT JOIN stg_score_source s ON s.id=o.source_id "
        "WHERE s.id IS NULL ORDER BY o.source_id"
    )
    for (source_id,) in cur.fetchall():
        issues.append({"table": "owners", "key": source_id, "reason": "mapping_without_exported_source"})
    cur.execute(
        "SELECT DISTINCT cs.source_id FROM stg_chart_score cs LEFT JOIN stg_score_source s "
        "ON s.id=cs.source_id WHERE s.id IS NULL ORDER BY cs.source_id"
    )
    for (source_id,) in cur.fetchall():
        issues.append({"table": "chart_score", "key": source_id, "reason": "unknown_source"})
    cur.execute(
        "SELECT DISTINCT cs.chart_id FROM stg_chart_score cs LEFT JOIN stg_chart c "
        "ON c.id=cs.chart_id WHERE c.id IS NULL ORDER BY cs.chart_id"
    )
    for (chart_id,) in cur.fetchall():
        issues.append({"table": "chart_score", "key": str(chart_id), "reason": "unknown_chart"})
    return issues, mapped


def apply(conn, cur, target, mapped, owner_rows):
    def table(name):
        return sql.SQL("{}.{}").format(sql.Identifier(target), sql.Identifier(name))

    cur.execute(
        """CREATE TEMP TABLE stg_song_resolved(
             source_song_id bigint PRIMARY KEY, target_song_id bigint NOT NULL
           ) ON COMMIT DROP"""
    )
    execute_values(
        cur, "INSERT INTO stg_song_resolved VALUES %s", sorted(mapped.items()), page_size=1000
    )
    cur.execute(
        sql.SQL("""UPDATE {target_song} s SET title=x.title,title_jp=x.title_jp,extra=x.extra
                   FROM stg_song x JOIN stg_song_resolved r ON r.source_song_id=x.id
                   WHERE s.id=r.target_song_id""").format(target_song=table("song"))
    )
    # Add the confirmed external identities to the target's own mapping.
    cur.execute(
        sql.SQL("""INSERT INTO {target_ext}(namespace,external_id,song_id)
                   SELECT e.namespace,e.external_id,r.target_song_id
                   FROM stg_song_external_id e JOIN stg_song_resolved r ON r.source_song_id=e.song_id
                   ON CONFLICT(namespace,external_id) DO UPDATE SET song_id=EXCLUDED.song_id""").format(
            target_ext=table("song_external_id")
        )
    )
    cur.execute(
        """CREATE TEMP TABLE stg_chart_resolved(
             source_chart_id bigint PRIMARY KEY, target_chart_id bigint NOT NULL
           ) ON COMMIT DROP"""
    )
    cur.execute(
        """SELECT c.id,c.song_id,c.course,c.side,c.stars,c.notes,c.rating_constant,c.extra,r.target_song_id
           FROM stg_chart c JOIN stg_song_resolved r ON r.source_song_id=c.song_id
           ORDER BY c.id"""
    )
    for chart_id, song_id, course, side, stars, notes, rating, extra, target_song in cur.fetchall():
        cur.execute(
            sql.SQL("""INSERT INTO {chart}(song_id,course,side,stars,notes,rating_constant,extra)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT(song_id,course,side) DO UPDATE SET
                         stars=EXCLUDED.stars,notes=EXCLUDED.notes,
                         rating_constant=EXCLUDED.rating_constant,extra=EXCLUDED.extra
                       RETURNING id""").format(chart=table("chart")),
            (target_song, course, side, stars, notes, rating, Json(extra)),
        )
        cur.execute(
            "INSERT INTO stg_chart_resolved VALUES (%s,%s)", (chart_id, cur.fetchone()[0])
        )
    cur.execute(
        sql.SQL("""INSERT INTO {source}(id,kind,region,extra)
                   SELECT id,kind,region,extra FROM stg_score_source
                   ON CONFLICT(id) DO UPDATE SET kind=EXCLUDED.kind,
                     region=EXCLUDED.region,extra=EXCLUDED.extra""").format(source=table("score_source"))
    )
    cur.execute(
        sql.SQL("""INSERT INTO {owner}(source_id,ourtaiko_user_id)
                   SELECT source_id,ourtaiko_user_id FROM stg_owner
                   ON CONFLICT(source_id) DO UPDATE SET ourtaiko_user_id=EXCLUDED.ourtaiko_user_id""").format(
            owner=table("source_owner")
        )
    )
    columns = ",".join(METRICS)
    cur.execute(
        sql.SQL("""INSERT INTO {score}(source_id,chart_id,{columns},extra)
                   SELECT cs.source_id,cr.target_chart_id,{prefixed},cs.extra
                   FROM stg_chart_score cs JOIN stg_chart_resolved cr ON cr.source_chart_id=cs.chart_id
                   ON CONFLICT(source_id,chart_id) DO UPDATE SET {updates},extra=EXCLUDED.extra""").format(
            score=table("chart_score"), columns=sql.SQL(columns),
            prefixed=sql.SQL(",").join(sql.SQL("cs.") + sql.Identifier(name) for name in METRICS),
            updates=sql.SQL(",").join(sql.Identifier(name) + sql.SQL("=EXCLUDED.") + sql.Identifier(name)
                                     for name in METRICS),
        )
    )
    cur.execute(
        sql.SQL("""DELETE FROM {score} ts
                   WHERE ts.source_id IN (SELECT id FROM stg_score_source)
                     AND NOT EXISTS (
                       SELECT 1 FROM stg_chart_score cs
                       JOIN stg_chart_resolved cr ON cr.source_chart_id=cs.chart_id
                       WHERE cs.source_id=ts.source_id AND cr.target_chart_id=ts.chart_id)""").format(
            score=table("chart_score")
        )
    )
    cur.execute("SELECT count(*) FROM stg_song")
    songs = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM stg_chart")
    charts = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM stg_score_source")
    sources = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM stg_chart_score")
    scores = cur.fetchone()[0]
    return {"song": songs, "chart": charts, "score_source": sources, "chart_score": scores,
            "owner": len(owner_rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--target-service", required=True)
    parser.add_argument("--target-schema", default="ourtaiko_handoff")
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--unmatched-csv", type=Path)
    parser.add_argument("--skip-source-song", action="append", default=[], type=int,
                        help="explicitly skip a source song id (repeatable); its charts/scores are skipped")
    args = parser.parse_args()
    target = args.target_schema
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target):
        parser.error("invalid target schema")
    report = {"status": "failed", "bundle": str(args.bundle), "target_schema": target}
    skip_ids = sorted(set(args.skip_source_song))
    unmatched_csv = args.unmatched_csv or args.report.with_suffix(".unmatched.csv")
    conn = psycopg2.connect(service=args.target_service,
                            application_name="ourtaiko-handoff-import", connect_timeout=10)
    try:
        cur = conn.cursor()
        try:
            cur.execute("SET LOCAL statement_timeout='600s'")
            cur.execute("""SELECT table_name FROM information_schema.tables
                WHERE table_schema=%s AND table_name=ANY(%s)""",
                        (target, list(REQUIRED)))
            if {row[0] for row in cur.fetchall()} != set(REQUIRED):
                raise ValueError("target schema lacks required handoff tables")
            manifest = _load(conn, cur, args.bundle)
            skipped = _skip_source_songs(cur, skip_ids)
            report["skipped_source"] = skipped
            issues, mapped = _issues(cur, target)
            if issues:
                conn.rollback()
                report.update({"status": "rejected", "issues": issues,
                               "issue_count": len(issues),
                               "manifest_counts": manifest.get("counts")})
                _write(args.report, report)
                if unmatched_csv.exists():
                    unmatched_csv.unlink()
                with open(unmatched_csv, "w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=["table", "key", "reason", "detail"])
                    writer.writeheader()
                    for item in issues:
                        detail = {k: v for k, v in item.items() if k not in ("table", "key", "reason")}
                        writer.writerow({"table": item["table"], "key": item["key"],
                                         "reason": item["reason"],
                                         "detail": json.dumps(detail, ensure_ascii=False)})
                unmatched_csv.chmod(0o600)
                print(json.dumps({"status": "rejected", "issues": len(issues),
                                  "report": str(args.report)}, ensure_ascii=False))
                return 2
            owner_rows = []
            cur.execute("SELECT source_id,ourtaiko_user_id FROM stg_owner ORDER BY source_id")
            owner_rows = cur.fetchall()
            counts = apply(conn, cur, target, mapped, owner_rows)
            conn.commit()
            report.update({"status": "applied", "counts": counts,
                           "manifest_counts": manifest.get("counts"), "issues": [],
                           "skipped_source": skipped})
            _write(args.report, report)
            if unmatched_csv.exists():
                unmatched_csv.unlink()
            print(json.dumps({"status": "applied", "counts": counts}, ensure_ascii=False))
            return 0
        except Exception as error:
            conn.rollback()
            report.update({"status": "error", "error": type(error).__name__, "message": str(error)})
            _write(args.report, report)
            raise
        finally:
            cur.close()
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
