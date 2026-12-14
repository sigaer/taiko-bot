"""Read one sealed Viewer snapshot. Only loader partitions can be written, never runtime."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import pwd
import resource
import sys
import traceback

BASE = Path('/opt/taiko-da2/current/lib/python3.11/site-packages')
EVIDENCE = Path('/root/da2-window-20261214/cut-6.jsonl')


def check(ok):
    if not ok:
        raise ValueError("Viewer delta boundary")


def target(conn, system_id, apply):
    from da2.db import DOMAINS
    from da2.ops.watch import DATA

    with conn, conn.cursor() as cur:
        cur.execute("""SELECT current_database(),session_user,current_setting('cluster_name'),
                    current_setting('data_directory'),system_identifier::text,pg_is_in_recovery(),
                    current_setting('listen_addresses'),inet_server_addr(),
                    (SELECT count(*) FROM pg_roles WHERE rolcanlogin),
                    (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'
                       AND usename<>'taiko_db_admin')
                    FROM pg_control_system()""")
        check(cur.fetchone() == ('taiko_da2','taiko_db_admin','taiko-da2',DATA,system_id,False,'',None,1,0))
        for domain in DOMAINS:
            cur.execute(f"SELECT EXISTS (SELECT FROM {domain}.migration_run WHERE source_system NOT IN ('viewer-extension','viewer-core','viewer-native','viewer-vault'))")
            check(not cur.fetchone()[0])
        if apply:
            cur.execute("SELECT pg_try_advisory_lock(200214)")
            check(cur.fetchone()[0])


def run(args):
    check(os.geteuid() == 0 and sys.flags.isolated and not any(
        k.startswith(('PG','TAIKO_DB_','DA2_TEST_')) for k in os.environ))
    check(Path('/etc/taiko-da2/maintenance').is_file())
    check(EVIDENCE.resolve(strict=True) == EVIDENCE and EVIDENCE.stat().st_uid == 0
          and not EVIDENCE.stat().st_mode & 0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(BASE)]
    import collect
    from da2_identity.delta import process, EXTENSIONS
    from da2.ops.production import DATABASE, SOCKET, PORT
    from da2_identity.core_delta import migrate
    from da2_identity.native_delta import migrate_native
    from da2.ops import hiroba_vault
    import psycopg2

    collect.check()
    with EVIDENCE.open() as fp:
        cut = json.loads(fp.readline())['MySQL']
    marks = {t:m for g in cut['domains'].values() for t,m in g['tables'].items()}
    account = pwd.getpwnam('taiko-pg')
    with collect.connect('viewer') as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        cur.execute("SELECT VERSION(),NOW(6)")
        version, captured = cur.fetchone()
        check(version == cut['version'])
        secret_mark = marks[hiroba_vault.TABLE]
        sealed = hiroba_vault.seal(cur, secret_mark)
        os.chdir('/')
        os.initgroups(account.pw_name, account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
        check(os.getresuid() == (account.pw_uid,)*3)
        with closing(psycopg2.connect(host=SOCKET, port=PORT, dbname=DATABASE,
                                     user='taiko_db_admin',connect_timeout=5,
                                     options='-c search_path=pg_catalog -c timezone=UTC -c lock_timeout=5000')) as conn:
            conn.set_session(readonly=not args.apply)
            target(conn, args.system_id, args.apply)
            proof = process(cur, marks, conn if args.apply else None)
            core = migrate(cur, conn, marks, args.apply)
            native = migrate_native(cur, conn, marks, args.apply)
            if args.apply:
                hiroba_vault.store(conn, secret_mark, sealed)
            db.rollback()
            print(json.dumps(dict(cut=cut['started'], checked=str(captured), apply=args.apply,
                                  sealed_credentials=len(sealed), native_tables=len(native), native_rows=sum(native.values()),
                                  core_tables=len(core), core_rows=sum(p['rows'] for p in core.values()),
                                  core_batches=sum(p['batches'] for p in core.values()),
                                  documents=sum(p['nodes'] for p in core.values()),
                                  conflicts=sum(p['conflicts'] for p in core.values()),
                                  checked_tables=len(proof), checked_rows=sum(p['rows'] for p in proof.values()),
                                  migration_tables=len(EXTENSIONS),
                                  migration_rows=sum(proof[n]['rows'] for n in EXTENSIONS),
                                  migration_batches=sum(proof[n]['batches'] for n in EXTENSIONS))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--scope', required=True, choices=['taiko-full'])
    parser.add_argument('--system-id', required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    try:
        run(parser.parse_args())
    except Exception as exc:
        # Never print parameters, SQL data or a driver error containing source material.
        print('HOLD', type(exc).__name__, getattr(exc, 'pgcode', None),
              [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)][-5:],
              file=sys.stderr)
        sys.exit(2)
