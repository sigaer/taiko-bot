"""Local Taiko DA2 monitoring and login isolation. Does not terminate other sessions."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import time
import shutil

from .production import SOCKET, PORT, CLUSTER, DATABASE

DATA = "/data/disk/taiko-da2/main"


def session_metrics(cur, accounts):
    def sample():
        cur.execute("""SELECT pid, state_change, state FROM pg_stat_activity
                       WHERE datname=current_database() AND usename=ANY(%s)""", (list(accounts),))
        return {(pid, changed): state for pid, changed, state in cur}

    sessions = sample()
    idle = {key for key, state in sessions.items() if state and state.startswith("idle in transaction")}
    confirmed = idle
    # A single sample also catches the network gap between two statements.
    # An aborted transaction always alerts immediately.
    if idle and all(sessions[key] == "idle in transaction" for key in idle):
        time.sleep(.1)
        cur.execute("SELECT pg_stat_clear_snapshot()")
        later = sample()
        confirmed = idle.intersection(later)
        confirmed.update(key for key, state in later.items() if state == "idle in transaction (aborted)")
    return dict(app_sessions=len(sessions), idle_tx=len(idle), idle_tx_confirmed=len(confirmed))


def inspect(cur, accounts, quarantine):
    from psycopg2 import sql
    cur.execute("""SELECT current_database(),current_setting('cluster_name'),current_setting('port'),
                current_setting('listen_addresses'),inet_server_addr(),session_user,
                current_setting('data_directory'),pg_is_in_recovery()""")
    if cur.fetchone() != (DATABASE, CLUSTER, str(PORT), "", None, "taiko_db_admin", DATA, False):
        raise ValueError("unexpected primary")
    cur.execute("""SELECT rolname,rolconnlimit FROM pg_roles
                   WHERE rolname=ANY(%s) AND NOT (rolsuper OR rolcreatedb OR rolcreaterole
                   OR rolreplication OR rolbypassrls OR rolinherit)""", (list(accounts),))
    if dict(cur.fetchall()) != accounts:
        raise ValueError("role drift")
    if quarantine:
        for user in sorted(accounts):
            cur.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(user)))
        return
    cur.execute(Path(__file__).with_name("health.sql").read_text())
    metrics = dict(zip([d.name for d in cur.description], cur.fetchone()))
    metrics.update(session_metrics(cur, accounts))
    cur.execute("""SELECT last_failed_time IS NOT NULL AND (last_archived_time IS NULL OR
                    last_failed_time>last_archived_time), count(*) FILTER (WHERE name LIKE '%.ready')
                    FROM pg_stat_archiver LEFT JOIN pg_ls_archive_statusdir() ON true
                    GROUP BY last_failed_time,last_archived_time""")
    metrics["archive_failure"], metrics["wal_waiting"] = cur.fetchone()
    fs = os.statvfs(DATA)
    metrics["free_pct"] = round(100 * fs.f_bavail / fs.f_blocks, 2)
    if DATA == "/data/disk/taiko-da2/main":
        from .local_backup import ROOT, SPOOL, GIB, stored
        cur.execute("SELECT system_identifier::text FROM pg_control_system()")
        backup = stored(cur.fetchone()[0])
        metrics["local_free"] = shutil.disk_usage(ROOT).free
        metrics["wal_bytes"] = sum(path.stat().st_size for path in SPOOL.iterdir())
        metrics["backup_age"] = int(time.time() - backup["verified"]) if backup else -1
        metrics["backup_bytes"] = backup["bytes"] if backup else 0
        metrics["local_alert"] = (metrics["local_free"] < 10*GIB or metrics["wal_bytes"] >= 4*GIB
                                  or not 0 <= metrics["backup_age"] <= 26*3600
                                  or metrics["backup_bytes"] >= 7*GIB)
    return metrics


def alarm(m):
    return (m.get("local_alert", False) or m["clients"] >= m["capacity"] - 28 or m["capacity"] != 112 or m["blocked"] or
            m["long_tx"] or m["idle_tx_confirmed"] or m["archiving"] != "on" or not m["last_archived_time"]
            or m["archive_failure"] or m["wal_waiting"] >= 2 or m["free_pct"] < 20)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", required=True, choices=["taiko-full"])
    parser.add_argument("action", choices=["metrics", "isolate"])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(args.action, DATABASE, SOCKET, PORT, "five service logins only; no connection")
        return
    from .access import BUDGET
    import psycopg2
    accounts = {"taiko_" + k: v[0] for k, v in BUDGET.items()}
    quarantine = args.action == "isolate"
    if (any(k.startswith(("PG", "DA2_TEST_")) for k in os.environ)
            or Path(SOCKET).resolve(strict=True) != Path(SOCKET)
            or Path(DATA).resolve(strict=True) != Path(DATA)):
        raise ValueError("environment drift")
    with closing(psycopg2.connect(host=SOCKET, port=PORT, dbname=DATABASE, user="taiko_db_admin",
                                 connect_timeout=4, passfile="/etc/taiko-da2/no-passfile",
                                 options="-c statement_timeout=5000 -c search_path=pg_catalog")) as conn:
        if quarantine:
            with conn, conn.cursor() as cur:
                inspect(cur, accounts, True)
        conn.set_session(readonly=True)
        with conn, conn.cursor() as cur:
            metrics = inspect(cur, accounts, False)
    print(json.dumps(metrics, default=str))
    if (metrics["app_sessions"] if quarantine else alarm(metrics)):
        sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("HOLD", type(exc).__name__, file=sys.stderr)
        sys.exit(2)
