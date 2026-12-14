"""Closed-window loader. No defaults for the action or write authorization."""

import argparse
import os
from pathlib import Path
import pwd
import resource
import sys
import traceback
from contextlib import closing

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUN = "f7871147-2b02-4316-a7df-3dd104669a0f"
PIN = "7719078179474263129"


def require(value):
    if not value:
        raise ValueError("Wave 3 guard")


def admin(*, isolated=False, wave5=False):
    import psycopg2
    from da2.ops.production import DATABASE, PORT, SOCKET
    from da2.ops.watch import DATA

    require(not wave5 or isolated)
    database = "taiko_da2_wave5" if wave5 else "taiko_da2_wave4" if isolated else DATABASE
    account = pwd.getpwnam("taiko-pg")
    gid = os.getegid()
    try:
        os.setegid(account.pw_gid)
        os.seteuid(account.pw_uid)
        conn = psycopg2.connect(
            host=SOCKET,
            port=PORT,
            dbname=database,
            user="taiko_db_admin",
            connect_timeout=4,
            passfile="/etc/taiko-da2/no-passfile",
            application_name="wave3-loader",
            options="-c search_path=pg_catalog -c lock_timeout=5000 -c timezone=UTC",
        )
    finally:
        os.seteuid(0)
        os.setegid(gid)
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT current_database(),session_user,current_setting('cluster_name'),
            current_setting('data_directory'),system_identifier::text,pg_is_in_recovery(),
            current_setting('listen_addresses'),inet_server_addr(),
            (SELECT count(*) FROM pg_roles WHERE rolcanlogin),
            (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'
                 AND usename<>'taiko_db_admin') FROM pg_control_system()""")
        require(cur.fetchone() == (database, "taiko_db_admin", "taiko-da2", DATA, PIN, False, "", None, 1, 0))
    return conn


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument(
        "action",
        choices=[
            "score",
            "growth",
            "viewer",
            "catalog",
            "compute",
            "verify",
            "gate",
            "receipts",
            "wave4",
            "wave5",
        ],
    )
    parser.add_argument(
        "--services",
        nargs="+",
        choices=["bot", "worker", "sync", "timer", "viewer", "cold", "bridge"],
        default=None,
    )
    parser.add_argument("--step")
    args = parser.parse_args()
    require(bool(args.step) == (args.action in ("wave4", "wave5")))
    require(sys.flags.isolated and os.geteuid() == 0 and os.getuid() == 0)
    require(not any(k.startswith(("PG", "TAIKO_", "DA2_")) for k in os.environ))
    require(Path("/etc/taiko-da2/maintenance").is_file())
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path[:0] = list(
        map(
            str,
            (
                HERE,
                ROOT,
                ROOT.parent / "taiko-forum/taiko_viewer/scripts",
                "/opt/taiko-da2/current/lib/python3.11/site-packages",
                ROOT / "packages/python-memory-runtime",
                "/opt/taiko-bot/current/lib/python3.11/site-packages",
            ),
        )
    )
    import collect

    collect.check()
    os.environ["TAIKO_DA2_RUN_ID"] = RUN
    with closing(admin()) as conn:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(hashtext(%s))", ("wave3/" + RUN,))
            require(cur.fetchone()[0])
        if args.apply and args.action in {"score", "viewer", "growth", "catalog", "compute"}:
            require(not os.path.lexists("/etc/taiko-da2/accepted-run.env"))
            with conn, conn.cursor() as cur:
                cur.execute("SELECT to_regclass('da2_endpoint.business_grant')")
                require(cur.fetchone() == (None,))
        import importlib

        if args.action == "wave5":
            require(not args.services)
            from wave5 import execute

            return execute(conn, args.step, args.apply)
        if args.action == "wave4":
            require(not args.services)
            from wave4 import execute

            return execute(conn, args.step, args.apply)
        module = importlib.import_module("wave3_" + args.action)
        if args.action == "gate":
            module.run(conn, args.apply, args.services)
        else:
            require(not args.services)
            module.run(conn, args.apply)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name, frame.lineno, frame.name)
        print(
            type(exc).__name__,
            getattr(exc, "pgcode", None),
            getattr(getattr(exc, "diag", None), "constraint_name", None),
        )
        sys.exit(1)
