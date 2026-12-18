"""Service-side entry point in the transient, private network namespace."""

import argparse
import os
from pathlib import Path
import pwd
import sys
import traceback

BASE = Path("/opt/taiko-da2/wave4-1214")
sys.path[:0] = [str(BASE / s) for s in ("ops", "bot", "lib")]
RUN = "e417d258-bd3e-47da-8b61-2bb15e43e03b"


def check(ok):
    if not ok:
        raise ValueError("write trial failed")


def permissions(service):
    from da2.ops.access import BUDGET
    from da2.runtime import session

    expected = {"da2_" + d + "_app" for d in BUDGET[service][1]}
    for d in BUDGET[service][1]:
        with session(d, readonly=True) as cur:
            cur.execute("""SELECT rolname FROM pg_roles WHERE pg_has_role(session_user,oid,'SET')
                AND rolname<>session_user""")
            check({r[0] for r in cur} == expected)
            cur.execute("""SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls,rolinherit
                FROM pg_roles WHERE rolname=session_user""")
            check(cur.fetchone() == (False,) * 6)
            cur.execute("""SELECT current_database(),session_user,current_user,da2_endpoint.authorized_run()::text,
                 has_database_privilege(session_user,current_database(),'CREATE')""")
            check(cur.fetchone() == ("taiko_da2_wave4", "taiko_" + service, "da2_" + d + "_app", RUN, False))
            cur.execute("SAVEPOINT role_guard")
            try:
                cur.execute(f"SET LOCAL ROLE da2_{d}_loader")
            except Exception as err:
                check(err.pgcode == "42501")
                cur.execute("ROLLBACK TO role_guard")
            else:
                raise RuntimeError("unexpected privilege")
    print(service, "SET roles", len(expected), "loader denied, target pinned")


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", choices=["taiko-full"], required=True)
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--apply", action="store_true")
    args = p.parse_args()
    if not args.apply:
        return
    case = os.environ["DA2_CASE"]
    service = os.environ["TAIKO_DA2_SERVICE"]
    check(os.getuid() == pwd.getpwnam("taiko-" + service).pw_uid and sys.flags.isolated)
    check(os.environ.get("TAIKO_DA2_WRITE_TRIAL") == "wave4" and os.environ["TAIKO_DA2_RUN_ID"] == RUN)
    check(os.environ["TAIKO_DA2_MODE"] == "production" and Path("/etc/taiko-da2/maintenance").is_file())
    check(
        set(os.listdir("/sys/class/net")) == {"lo"}
        and not os.access("/home/sigaer", os.X_OK)
        and not os.access("/run/mysqld", os.X_OK)
        and not os.access("/tmp/mysql.sock", os.F_OK)
    )
    if service == "viewer":
        script = BASE / "viewer/scripts/da2-wave4.mjs"
        os.execv(BASE / "node", [str(BASE / "node"), str(script), *sys.argv[1:]])
    if case == "sync-channel":
        from wave4_sync import serve

        check(service == "sync")
        serve()
        return
    permissions(service)
    if case == "cold-bot":
        from wave4_web import cold_bot, guard

        sys.addaudithook(guard)
        cold_bot()
        return
    from wave4_business import execute

    execute(case)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        for f in traceback.extract_tb(e.__traceback__)[-12:]:
            print(Path(f.filename).name, f.lineno, f.name)
        print(
            type(e).__name__,
            getattr(e, "pgcode", None),
            getattr(getattr(e, "diag", None), "constraint_name", None),
        )
        sys.exit(1)
