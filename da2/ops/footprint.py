"""Aggregate-only PostgreSQL lab accounting. Require the actual isolated PGDATA and instance ID."""
import argparse
import json
import os

from da2.db import laboratory
from da2.ops.staging_nodes import TARGETS, require

TABLES = """
SELECT n.nspname AS schema, c.relname AS relation, pg_relation_size(c.oid) AS heap,
       pg_indexes_size(c.oid) AS indexes,
       coalesce(pg_total_relation_size(nullif(c.reltoastrelid,0)),0) AS toast,
       pg_total_relation_size(c.oid) AS total
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind IN ('r','m','S') AND n.nspname NOT LIKE 'pg_%'
AND n.nspname<>'information_schema' ORDER BY total DESC,n.nspname,c.relname
"""
INDEXES = """
WITH x AS (
 SELECT n.nspname AS schema, c.relname AS relation, i.relname AS index_name,
        pg_relation_size(i.oid) AS main,pg_total_relation_size(i.oid) AS total,
        ix.indisvalid AND ix.indisready AND ix.indislive AS valid,
        (to_jsonb(ix)-'indexrelid'-'indisprimary'-'indisclustered'-'indisreplident'-'indcheckxmin') AS signature
 FROM pg_index ix JOIN pg_class i ON i.oid=ix.indexrelid JOIN pg_class c ON c.oid=ix.indrelid
 JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
)
SELECT schema,relation,index_name,main,total,valid,count(*) OVER (PARTITION BY signature) AS equivalent
FROM x ORDER BY total DESC,schema,index_name
"""


def collect(conn, system):
    def rows(query):
        cur.execute(query)
        return [dict(zip((col.name for col in cur.description), r, strict=True)) for r in cur]

    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SELECT system_identifier::text FROM pg_control_system()")
        require(cur.fetchone() == (system,))
        result = rows("""SELECT clock_timestamp() AS observed,pg_database_size(current_database()) db_bytes,
                       (SELECT sum(size) FROM pg_ls_waldir() WHERE name ~ '^[A-F0-9]{24}$') segment_bytes,
                       wal_bytes,stats_reset FROM pg_stat_wal""")[0]
        result["relations"] = rows(TABLES)
        for r in result["relations"]:
            r["aux"] = r["total"] - r["heap"] - r["indexes"] - r["toast"]
        result["indexes"] = rows(INDEXES)
        return result


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = os.getenv("DA2_TEST_SOCKET")
    require(root in TARGETS and os.getenv("DA2_TEST_DB") == "da2_offline_test")
    if args.dry_run:
        print("read-only relation, index and WAL statistics", root)
        return
    with laboratory() as conn:
        print(json.dumps(collect(conn, TARGETS[root][0]), default=str))


if __name__ == "__main__":
    main()
