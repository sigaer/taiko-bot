"""Private cold start/stop. Never change ingress or start the old service units."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import pwd
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]), "/opt/taiko-da2/current/lib/python3.11/site-packages"]
from final_catalog import verify_catalog
from wave3 import admin, PIN, RUN, require
from wave3_verify import ENV, verify_grants
from wave3_gate import replace, HBA
from da2.ops.access import BUDGET
from da2.ops.production import DATABASE, SOCKET, PORT

UNITS = ["taiko-da2@" + name + ".service" for name in BUDGET]
TARGET = "taiko-da2-internal.target"
SOCKETS = ["taiko-da2-read.socket", "taiko-da2-compute.socket"]
PROD = HERE / "production"
CLOSED = (PROD / "pg_hba.bootstrap").read_bytes()
LOCAL = (PROD / "pg_hba.conf").read_bytes()
FLAG = Path("/etc/taiko-da2/internal.env")
VALUE = "TAIKO_DA2_INTERNAL_RUN=" + RUN + "\n"


def ctl(*args):
    return subprocess.check_output(["systemctl", *args], text=True).strip()


def role_state(conn, state):
    require(state in ("LOGIN", "NOLOGIN"))
    with conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(),session_user,system_identifier::text FROM pg_control_system()")
        require(cur.fetchone() == (DATABASE, "taiko_db_admin", PIN))
        for role in BUDGET:
            cur.execute(f"ALTER ROLE taiko_{role} {state}")


def shutdown(conn):
    require(HBA.read_bytes() in (CLOSED, LOCAL))
    role_state(conn, "NOLOGIN")
    if HBA.read_bytes() == LOCAL:
        replace(conn, LOCAL, CLOSED)
    ctl("stop", TARGET, *UNITS, *SOCKETS)
    if FLAG.exists():
        require(FLAG.read_text() == VALUE and not FLAG.is_symlink())
        FLAG.unlink()
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
          AND usename=ANY(%s)""", (["taiko_" + name for name in BUDGET],))
        require(cur.fetchone() == (0,))
    print("private target stopped, bootstrap HBA, application sessions 0")


def stop():
    import psycopg2
    user = pwd.getpwnam("taiko-pg")
    try:
        os.seteuid(user.pw_uid)
        conn = psycopg2.connect(host=SOCKET, port=PORT, dbname=DATABASE, user="taiko_db_admin",
                                options="-c search_path=pg_catalog", connect_timeout=4)
    finally:
        os.seteuid(0)
    with closing(conn):
        shutdown(conn)


def ready():
    for unit in [*UNITS, *SOCKETS]:
        require(ctl("is-active", unit) == "active")
        print(unit, "active")
    for name, port in (("bot", 37564), ("viewer", 3100)):
        unit = f"taiko-da2@{name}.service"
        for attempt in range(40):
            pid = int(ctl("show", unit, "--property=MainPID", "--value"))
            require(pid > 1 and ctl("show", unit, "--property=PrivateNetwork", "--value") == "yes")
            listeners = Path(f"/proc/{pid}/net/tcp").read_text().splitlines()[1:]
            if any(line.split()[1:2] == [f"0100007F:{port:04X}"] and line.split()[3] == "0A"
                   for line in listeners):
                print(name, "private listener ready", port)
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("private listener not ready")


def prepare(conn, apply):
    require(not os.path.lexists(FLAG) and HBA.read_bytes() == CLOSED)
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(200214)")
        require(cur.fetchone() == (True,))
        verify_grants(cur)
        verify_catalog(cur)
        cur.execute("""SELECT (SELECT count(*) FROM score.outbox WHERE status<>'delivered'),
               (SELECT count(*) FROM portfolio.outbox WHERE status<>'delivered'),
               (SELECT count(*) FROM product.web_data_sync_receipts WHERE log_id IS NULL)""")
        require(cur.fetchone() == (0, 0, 0))
        cur.execute((PROD / "business.sql").read_text())
        cur.execute((PROD / "song_locks.sql").read_text())
        cur.execute((PROD / "traffic.sql").read_text())
        cur.execute((PROD / "delivery_receipt.sql").read_text())
        print("pending publications 0, unresolved receipts 0, app contracts valid")
    if not apply:
        conn.rollback()
        return
    conn.commit()
    try:
        with FLAG.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(VALUE)
        replace(conn, CLOSED, LOCAL)
        role_state(conn, "LOGIN")
        ctl("start", TARGET)
        ready()
    except BaseException:
        shutdown(conn)
        raise


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    parser.add_argument("action", choices=["start", "stop"])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    require(sys.flags.isolated and os.getuid() == os.geteuid() == 0)
    require(not any(k.startswith(("PG", "TAIKO_", "DA2_")) for k in os.environ))
    if args.action == "stop":
        if args.apply:
            stop()
        return
    require(Path("/etc/taiko-da2/maintenance").is_file() and ENV.read_text() == "TAIKO_DA2_RUN_ID=" + RUN + "\n")
    import collect
    collect.check()
    with closing(admin()) as conn:
        prepare(conn, args.apply)


if __name__ == "__main__":
    main()
