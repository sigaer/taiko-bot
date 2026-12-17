"""Verify that the daily catalog projection is a true no-op on unchanged data."""
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
from uuid import UUID
import psycopg2
from da2.slim import catalog as slim_catalog
from taiko_bot.catalog_identity import identity_map


def digest(cur, table):
    cur.execute(f"SELECT coalesce(md5(string_agg(x::text,E'\\n' ORDER BY x::text)),'') FROM (SELECT * FROM {table}) x")
    return cur.fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    run = str(args.run_id)
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-upsert-validate", connect_timeout=10)
    report = {}
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ WRITE")
            songs, raw = slim_catalog.catalogue_rows(cur)
            cur.execute("SELECT convert_from(original_bytes,'UTF8') FROM catalog.dataset WHERE run_id=%s AND name='constants_id_v2.csv'", (run,))
            constants = cur.fetchone()[0]
            cur.execute("SELECT attributes FROM catalog.item WHERE run_id=%s AND name='ourtaiko_charts.json' ORDER BY ordinal", (run,))
            charts = []
            for (value,) in cur:
                if isinstance(value, list):
                    charts.extend(value)
                elif isinstance(value, dict):
                    charts.append(value)
            aliases = identity_map(songs)
            tables = ("da2_slim.song", "da2_slim.chart", "da2_slim.song_external_id")
            before = {name: digest(cur, name) for name in tables}
            slim_catalog.upsert(cur, songs, constants=constants, raw_songs=raw,
                                ourtaiko_charts=charts, aliases=aliases)
            after_first = {name: digest(cur, name) for name in tables}
            cur.execute("""SELECT relname,n_tup_ins,n_tup_upd,n_tup_del
                           FROM pg_stat_xact_user_tables
                           WHERE schemaname='da2_slim' AND relname IN ('song','chart','song_external_id')
                           ORDER BY relname""")
            first_stats = {name: {"insert": ins, "update": upd, "delete": dele}
                           for name, ins, upd, dele in cur}
            slim_catalog.upsert(cur, songs, constants=constants, raw_songs=raw,
                                ourtaiko_charts=charts, aliases=aliases)
            after_second = {name: digest(cur, name) for name in tables}
            cur.execute("""SELECT relname,n_tup_ins,n_tup_upd,n_tup_del
                           FROM pg_stat_xact_user_tables
                           WHERE schemaname='da2_slim' AND relname IN ('song','chart','song_external_id')
                           ORDER BY relname""")
            second_stats = {}
            for name, ins, upd, dele in cur:
                first = first_stats.get(name, {"insert": 0, "update": 0, "delete": 0})
                second_stats[name] = {"insert": ins - first["insert"],
                                      "update": upd - first["update"],
                                      "delete": dele - first["delete"]}
            report = {"first_equal": before == after_first,
                      "second_equal": after_first == after_second,
                      "before": before, "after_first": after_first, "after_second": after_second,
                      "first_stats": first_stats, "second_stats": second_stats,
                      "songs": len(songs), "charts": len(charts), "aliases": len(aliases)}
            cur.execute("ROLLBACK")
    finally:
        conn.close()
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
