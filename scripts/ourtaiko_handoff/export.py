"""Write the OurTaiko handoff as one migration file.

The file is a single transaction for ``psql``: it creates the handoff tables,
loads the catalogue, then loads current scores by joining them to the catalogue
on ``(song, course, side)``.  It reads ``da2_slim`` and the latest stored
OurTaiko catalogue revision, read-only, in one snapshot.

Scores are exported only for the accounts named on the command line: the ones
in ``--owners`` (with their OurTaiko user) and, with ``--unclaimed``, every
other account with current scores (owner left empty, to be claimed later).
With neither the file carries the catalogue only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .model import BY_NAME, DEFAULT_SCHEMA, check_schema, ddl

FORMAT = "ourtaiko-handoff-v2"
COURSES = {"easy": 1, "normal": 2, "hard": 3, "oni": 4, "edit": 5, "ura": 5}
SIDES = ("single", "p1", "p2")
HIROBA_CROWN = {"played": 0, "silver": 1, "gold": 2, "dondaful": 3}
METRICS = ("high_score", "good_cnt", "ok_cnt", "ng_cnt", "combo_cnt", "pound_cnt",
           "stage_cnt", "clear_cnt", "full_combo_cnt", "dondaful_combo_cnt")
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
SCORE_KEY = ("player_id", "song_id", "course", "side")
INT4 = 2 ** 31 - 1


def owners(path):
    """Read an explicit ``source_id -> ourtaiko_user_id`` map from CSV or JSON."""
    raw = Path(path).read_text(encoding="utf-8-sig")
    if Path(path).suffix.lower() == ".json":
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise ValueError("owner map must be a list")
    else:
        rows = list(csv.DictReader(raw.splitlines()))
    result = {}
    for row in rows:
        source = row.get("source_id") if isinstance(row, dict) else None
        user = row.get("ourtaiko_user_id") if isinstance(row, dict) else None
        if (not isinstance(source, str) or not source or not isinstance(user, str) or not user
                or source in result):
            raise ValueError("invalid or duplicate owner mapping")
        result[source] = user
    return result


def crown(source_crown, clear, full_combo, dondaful):
    """0 none, 1 clear, 2 full combo, 3 all-good.

    Hiroba reports the crown itself and no reliable counts, so its icon wins.
    """
    if source_crown is not None:
        if source_crown not in HIROBA_CROWN:
            raise ValueError(f"unknown crown {source_crown!r}")
        return HIROBA_CROWN[source_crown]
    return 3 if dondaful else 2 if full_combo else 1 if clear else 0


def difficulty_ids(charts):
    """``(ourtaiko song id, course, side) -> difficulty id`` from an OurTaiko catalogue revision.

    A key that OurTaiko lists more than once has no single answer and maps to ``None``.
    """
    found = {}
    for entry in charts:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        for difficulty in entry.get("difficulties") or []:
            if not isinstance(difficulty, dict):
                continue
            course = COURSES.get(str(difficulty.get("course", "")).strip().lower())
            side = str(difficulty.get("side") or "single").strip().lower()
            number = difficulty.get("id")
            if course is None or side not in SIDES or type(number) is not int:
                continue
            key = (entry["id"], course, side)
            found[key] = number if key not in found else None
    return found


def copy_text(value):
    """One field of PostgreSQL's COPY text format."""
    if value is None:
        return "\\N"
    if value is True or value is False:
        return "t" if value else "f"
    text = str(value)
    if "\x00" in text:
        raise ValueError("NUL cannot be stored in a text column")
    return (text.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r"))


def timestamp(value):
    return value if isinstance(value, str) and TIMESTAMP.fullmatch(value) else None


class Output:
    def __init__(self, handle):
        self.handle = handle
        self.digest = hashlib.sha256()
        self.size = 0

    def write(self, text):
        raw = text.encode("utf-8")
        self.handle.write(raw)
        self.digest.update(raw)
        self.size += len(raw)

    def copy(self, table, columns, rows):
        """Write one COPY block; returns the number of rows."""
        self.write(f"COPY {table} ({', '.join(columns)}) FROM stdin;\n")
        count = 0
        for row in rows:
            if len(row) != len(columns):
                raise ValueError("row does not match its columns")
            self.write("\t".join(copy_text(value) for value in row) + "\n")
            count += 1
        self.write("\\.\n\n")
        return count


def upsert(schema, name, conflict, keep=()):
    """Insert a staged table, updating rows that already exist.

    ``keep`` columns hold on to the target's value when the file brings none.
    """
    table = BY_NAME[name]
    columns = ", ".join(table.names)
    updates = ", ".join(
        f"{column} = COALESCE(EXCLUDED.{column}, {name}.{column})" if column in keep
        else f"{column} = EXCLUDED.{column}"
        for column in table.names if column not in conflict and column != "id"
    )
    return (f"INSERT INTO {schema}.{name} ({columns})\nSELECT {columns} FROM _{name}\n"
            f"ON CONFLICT ({', '.join(conflict)}) DO UPDATE SET {updates};\n")


def read_players(cur, owner_map, unclaimed):
    cur.execute(
        "SELECT id,kind,region,extra->>'writer_source' FROM da2_slim.score_source "
        "WHERE extra->>'current_present'='true' AND kind<>'merged' "
        "AND coalesce(extra->>'deleted','')<>'true' AND coalesce(extra->>'excluded','')<>'true'"
    )
    current = {row[0]: row for row in cur}
    missing = sorted(set(owner_map) - set(current))
    if missing:
        raise ValueError("mapped account has no exportable current scores: " + ", ".join(missing[:20]))
    chosen = sorted(current) if unclaimed else sorted(owner_map)
    return [(*current[sid], owner_map.get(sid)) for sid in chosen]


def read_scores(conn, ids):
    """Yield staged score rows, in the staging column order."""
    cursor = conn.cursor(name="ourtaiko_handoff_scores")
    cursor.itersize = 5000
    cursor.execute(
        "SELECT cs.source_id,c.song_id,c.course,c.side,cs.extra->>'_hiroba_crown',cs.best_score_rank,"
        + ",".join("cs." + metric for metric in METRICS)
        + ",cs.extra->>'highscore_datetime',cs.extra->>'update_datetime' "
        "FROM da2_slim.chart_score cs JOIN da2_slim.chart c ON c.id=cs.chart_id "
        "WHERE cs.source_id=ANY(%s) ORDER BY cs.source_id,cs.chart_id", (ids,))
    try:
        for source, song, course, side, source_crown, rank, *rest in cursor:
            metrics, (high_at, updated_at) = rest[:-2], rest[-2:]
            if any(value is not None and not 0 <= value <= INT4 for value in metrics):
                raise ValueError(f"score of {source} on song {song} is outside the integer range")
            counts = dict(zip(METRICS, metrics))
            yield (source, song, course, side,
                   crown(source_crown, counts["clear_cnt"], counts["full_combo_cnt"],
                         counts["dondaful_combo_cnt"]),
                   rank if rank is not None and 0 <= rank <= 32767 else None,
                   *metrics, timestamp(high_at), timestamp(updated_at))
    finally:
        cursor.close()


def export(conn, handle, owner_map=None, unclaimed=False, schema=DEFAULT_SCHEMA):
    """Write the migration to ``handle`` (binary) and return its report."""
    check_schema(schema)
    owner_map = owner_map or {}
    out = Output(handle)
    score = BY_NAME["chart_score"]
    staged_score = SCORE_KEY + score.names[2:]
    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SET LOCAL statement_timeout='600s'; SET LOCAL lock_timeout='1s'")

        cur.execute("SELECT song_id FROM da2_slim.song_external_id WHERE namespace='ourtaiko' "
                    "GROUP BY 1 HAVING count(*)>1 ORDER BY 1")
        several = [row[0] for row in cur]
        if several:
            raise ValueError("songs with more than one OurTaiko id: " + ", ".join(map(str, several[:20])))
        cur.execute(
            "SELECT s.id,o.external_id,s.title,nullif(s.title_jp,''),nullif(s.extra->>'subtitle',''),"
            "nullif(s.extra->>'type',''),nullif(nullif(s.extra->>'bpm',''),'0'),s.extra->>'shelf_status' "
            "FROM da2_slim.song s LEFT JOIN da2_slim.song_external_id o "
            "ON o.song_id=s.id AND o.namespace='ourtaiko' ORDER BY s.id")
        songs = cur.fetchall()
        if any(row[-1] not in ("0", "1", "2") for row in songs):
            raise ValueError("song without a known arcade status")
        songs = [(*row[:-1], int(row[-1])) for row in songs]
        ourtaiko_of = {row[0]: row[1] for row in songs}

        cur.execute("SELECT digest,fetched_at,charts FROM da2_catalog.ourtaiko_input "
                    "ORDER BY fetched_at DESC LIMIT 1")
        feed = cur.fetchone()
        if feed is None:
            raise ValueError("no stored OurTaiko catalogue revision")
        feed_digest, feed_time, feed_charts = feed
        known = difficulty_ids(feed_charts)
        cur.execute("SELECT id,song_id,course,side,stars,notes,rating_constant FROM da2_slim.chart ORDER BY id")
        charts = [(*row, known.get((ourtaiko_of[row[1]], row[2], row[3]))) for row in cur]
        matched = [row[-1] for row in charts if row[-1] is not None]
        if len(set(matched)) != len(matched):
            raise ValueError("one OurTaiko difficulty matches more than one chart")

        cur.execute("SELECT namespace,external_id,song_id FROM da2_slim.song_external_id "
                    "WHERE namespace<>'ourtaiko' ORDER BY namespace,external_id")
        external = cur.fetchall()
        players = read_players(cur, owner_map, unclaimed)
        ids = [row[0] for row in players]
        cur.execute("SELECT count(*) FROM da2_slim.chart_score WHERE source_id=ANY(%s)", (ids,))
        score_count = cur.fetchone()[0]
        unmatched = {row[0]: row for row in charts if row[-1] is None}
        cur.execute("SELECT chart_id,count(*) FROM da2_slim.chart_score "
                    "WHERE source_id=ANY(%s) AND chart_id=ANY(%s) GROUP BY 1", (ids, list(unmatched)))
        unmatched_scores = dict(cur.fetchall())
        titles = {row[0]: row[2] for row in songs}

        report = {
            "format": FORMAT,
            "schema": schema,
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ourtaiko_catalogue": {"digest": feed_digest, "fetched_at": feed_time.isoformat(timespec="seconds")},
            "counts": {"song": len(songs), "chart": len(charts), "song_external_id": len(external),
                       "player": len(players), "chart_score": score_count},
            "players_with_owner": sum(1 for row in players if row[-1] is not None),
            "songs_without_ourtaiko_id": [{"song_id": row[0], "title": row[2]} for row in songs if row[1] is None],
            "charts_without_ourtaiko_difficulty": [
                {"song_id": row[1], "title": titles[row[1]], "course": row[2], "side": row[3],
                 "stars": row[4], "song_in_ourtaiko": ourtaiko_of[row[1]] is not None,
                 "scores": unmatched_scores.get(chart_id, 0)}
                for chart_id, row in unmatched.items()],
        }
        report["scores_without_ourtaiko_difficulty"] = sum(
            item["scores"] for item in report["charts_without_ourtaiko_difficulty"])
        counts = report["counts"]

        out.write(
            f"-- taiko-bot -> OurTaiko 交接迁移（{FORMAT}）\n"
            f"-- 导出时间 {report['exported_at']}；OurTaiko 曲库修订 {feed_digest[:12]}"
            f"（{report['ourtaiko_catalogue']['fetched_at']}）\n"
            f"-- 曲目 {counts['song']}，谱面 {counts['chart']}，外部编号 {counts['song_external_id']}，"
            f"账号 {counts['player']}，成绩 {counts['chart_score']}\n"
            "-- 用法：psql -X -v ON_ERROR_STOP=1 -d <库> -f <本文件>\n"
            "-- 整个文件是一个事务，任何一步失败都会整体回滚；可以重复执行。\n"
            "\\set ON_ERROR_STOP on\n"
            "SET client_encoding = 'UTF8';\n"
            "SET standard_conforming_strings = on;\n"
            "BEGIN;\n\n"
            f"CREATE SCHEMA IF NOT EXISTS {schema};\n\n" + ddl(schema) + "\n"
            "-- 1. 曲库\n"
            + "".join(f"CREATE TEMP TABLE _{name} (LIKE {schema}.{name}) ON COMMIT DROP;\n"
                      for name in ("song", "chart", "song_external_id", "player"))
            + f"CREATE TEMP TABLE _score (LIKE {schema}.chart_score) ON COMMIT DROP;\n"
            "ALTER TABLE _score DROP COLUMN chart_id, ADD COLUMN song_id bigint NOT NULL,\n"
            "    ADD COLUMN course smallint NOT NULL, ADD COLUMN side text NOT NULL;\n\n")
        written = {
            "song": out.copy("_song", BY_NAME["song"].names, songs),
            "chart": out.copy("_chart", BY_NAME["chart"].names, charts),
            "song_external_id": out.copy("_song_external_id", BY_NAME["song_external_id"].names, external),
        }
        out.write(
            "-- OurTaiko 的 ID 换了归属时先腾出来，否则唯一约束会拦住更新。\n"
            f"UPDATE {schema}.song t SET ourtaiko_id = NULL WHERE ourtaiko_id IS NOT NULL\n"
            "  AND NOT EXISTS (SELECT 1 FROM _song s WHERE s.id = t.id AND s.ourtaiko_id = t.ourtaiko_id);\n"
            f"UPDATE {schema}.chart t SET ourtaiko_difficulty_id = NULL WHERE ourtaiko_difficulty_id IS NOT NULL\n"
            "  AND NOT EXISTS (SELECT 1 FROM _chart c WHERE c.song_id = t.song_id AND c.course = t.course\n"
            "    AND c.side = t.side AND c.ourtaiko_difficulty_id = t.ourtaiko_difficulty_id);\n"
            + upsert(schema, "song", ("id",))
            + upsert(schema, "chart", ("song_id", "course", "side"))
            + upsert(schema, "song_external_id", ("namespace", "external_id"))
            + "\n-- 2. 账号与成绩：成绩按（曲目，难度，侧）对到谱面\n")
        written["player"] = out.copy("_player", BY_NAME["player"].names, players)
        written["chart_score"] = out.copy("_score", staged_score, read_scores(conn, ids))
        if written != counts:
            raise ValueError(f"source changed during export: {written} != {counts}")
        score_columns = ", ".join(score.names)
        out.write(
            upsert(schema, "player", ("id",), keep=("ourtaiko_user_id",))
            + f"DELETE FROM {schema}.chart_score WHERE player_id IN (SELECT id FROM _player);\n"
            f"INSERT INTO {schema}.chart_score ({score_columns})\n"
            f"SELECT {', '.join(('c.id' if name == 'chart_id' else 't.' + name) for name in score.names)}\n"
            f"FROM _score t JOIN {schema}.chart c USING (song_id, course, side);\n\n"
            "-- 3. 核对：行数对不上就整体回滚\n"
            "DO $check$\nDECLARE\n  loaded bigint;\nBEGIN\n"
            + "".join(
                f"  SELECT count(*) INTO loaded FROM {source};\n"
                f"  IF loaded <> {counts[name]} THEN\n"
                f"    RAISE EXCEPTION '{name}: expected {counts[name]} rows, found %', loaded;\n  END IF;\n"
                for name, source in (
                    ("song", f"{schema}.song WHERE id IN (SELECT id FROM _song)"),
                    ("chart", f"{schema}.chart JOIN _chart USING (song_id, course, side)"),
                    ("song_external_id",
                     f"{schema}.song_external_id JOIN _song_external_id USING (namespace, external_id, song_id)"),
                    ("player", f"{schema}.player WHERE id IN (SELECT id FROM _player)"),
                    ("chart_score", f"{schema}.chart_score WHERE player_id IN (SELECT id FROM _player)"),
                ))
            + "END\n$check$;\n\nCOMMIT;\n")
    report["bytes"] = out.size
    report["sha256"] = out.digest.hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True,
                        help="libpq connection string of the DA2 database, e.g. 'service=da2_readonly'")
    parser.add_argument("--output", required=True, type=Path, help="migration file to create")
    parser.add_argument("--owners", type=Path, help="CSV or JSON with source_id, ourtaiko_user_id")
    parser.add_argument("--unclaimed", action="store_true",
                        help="also export every other account with current scores, without an owner")
    parser.add_argument("--schema", default=DEFAULT_SCHEMA, help="target schema (default: %(default)s)")
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists():
        parser.error("output already exists")
    check_schema(args.schema)
    owner_map = owners(args.owners) if args.owners else {}
    import psycopg2

    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = psycopg2.connect(args.source, application_name="ourtaiko-handoff-export", connect_timeout=10)
    descriptor, temporary = tempfile.mkstemp(prefix=".ourtaiko-handoff-", dir=output.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            report = export(conn, handle, owner_map, args.unclaimed, args.schema)
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temporary, output)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    finally:
        conn.close()
    print(json.dumps({"output": str(output), **report}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
