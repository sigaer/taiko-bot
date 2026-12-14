"""Upgrade a quarantined DA2 instance before runtime activation. No login or business run creation."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import pwd

from .access import BUDGET
from .production import CLUSTER, DATABASE, PORT, SOCKET
from .watch import DATA
from ..db import DOMAINS


def preflight(conn, expected, allow_loader=False):
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT current_database(), session_user, current_setting('data_directory'),
          current_setting('cluster_name'),current_setting('listen_addresses'),inet_server_addr(),
          pg_is_in_recovery(),system_identifier::text,current_setting('server_version_num')::int / 10000
          FROM pg_control_system()""")
        if cur.fetchone() != (DATABASE, 'taiko_db_admin', DATA, CLUSTER, '', None, False, expected, 16):
            raise ValueError("unexpected PG16 primary")
        cur.execute("SELECT rolname FROM pg_roles WHERE rolcanlogin")
        if cur.fetchall() != [('taiko_db_admin',)]:
            raise ValueError("login gate not closed")
        cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)",
                    (['taiko_' + name for name in BUDGET],))
        if len(cur.fetchall()) != len(BUDGET):
            raise ValueError("incomplete service roles")
        cur.execute("""SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'
                    AND pid<>pg_backend_pid()""")
        if cur.fetchone()[0]:
            raise ValueError("concurrent client")
        versions = {}
        for domain in DOMAINS:
            cur.execute(f"""SELECT max(version), EXISTS(SELECT FROM {domain}.migration_run
                        WHERE NOT %s OR source_system NOT IN ('viewer-core','viewer-extension','viewer-native','viewer-vault'))
                         FROM {domain}.schema_history""", (allow_loader,))
            versions[domain], populated = cur.fetchone()
            if populated:
                raise ValueError("non-empty domain")
        return versions


def main():
    import psycopg2
    from da2.bootstrap import prepare
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    parser.add_argument("--system-id", required=True)
    parser.add_argument("--loader-only", action="store_true", help="accept existing sealed Viewer inputs")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if (os.geteuid() != pwd.getpwnam("taiko-pg").pw_uid or
            any(k.startswith(("PG", "DA2_TEST_", "TAIKO_DB_")) for k in os.environ)
            or not Path("/etc/taiko-da2/maintenance").is_file()
            or any(Path(p).resolve(strict=True) != Path(p) for p in (SOCKET, DATA))):
        parser.error("local maintenance required")
    with closing(psycopg2.connect(host=SOCKET, port=PORT, dbname=DATABASE, user="taiko_db_admin",
                                 connect_timeout=4, passfile="/dev/null",
                                 options="-c search_path=pg_catalog -c lock_timeout=3000")) as conn:
        conn.set_session(readonly=True)
        before = preflight(conn, args.system_id, args.loader_only)
        if args.apply:
            conn.set_session(readonly=False)
            prepare(conn)
            conn.set_session(readonly=True)
        print(json.dumps(dict(before=before, after=preflight(conn, args.system_id, args.loader_only), applied=args.apply)))


if __name__ == "__main__":
    main()
