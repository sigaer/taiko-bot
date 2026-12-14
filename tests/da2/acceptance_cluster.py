"""Disposable acceptance cluster in a private mount/network namespace. No production endpoint."""
import argparse
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from da2.bootstrap import prepare
from da2.runtime import activate
from da2.ops.access import BUDGET, provision
from da2.ops.production import SOCKET, DATABASE, PORT, CLUSTER
from da2.ops.vault import enroll
import psycopg2


def check(value):
    if not value:
        raise RuntimeError("acceptance isolation failed")


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=60, **kwargs)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    opts = parser.parse_args()
    if not opts.apply:
        print("new temporary cluster, private /run and host key, 5 roles, no TCP, no external effects")
        return
    check(os.geteuid() == 0)
    if not os.getenv("DA2_NS_PARENT"):
        env = dict(os.environ, DA2_NS_PARENT=str(os.getpid()))
        run("unshare", "--mount", "--net", "--propagation", "private", sys.executable,
            *sys.argv, env=env)
        return
    for ns in ("mnt", "net"):
        check(os.readlink("/proc/self/ns/" + ns) != os.readlink("/proc/1/ns/" + ns))
    os.umask(0o077)
    for target in ("/run", "/var/lib/systemd"):
        run("mount", "-t", "tmpfs", "-o", "size=32m,mode=0755", "tmpfs", target)
    for config in ("/etc/taiko-runtime.env", "/etc/taiko-viewer.env"):
        if Path(config).exists():
            run("mount", "--bind", "/dev/null", config)
    for hidden in ("/home/sigaer/taiko", "/home/sigaer/.taiko-owner-review"):
        if Path(hidden).is_dir():
            run("mount", "-t", "tmpfs", "-o", "size=1m,mode=000", "tmpfs", hidden)
    check(not Path("/var/lib/systemd/credential.secret").exists())
    path = Path(SOCKET)
    path.mkdir()
    uid = 231215
    os.chown(path, uid, uid)
    passwd = Path("/run/passwd")
    passwd.write_bytes(Path("/etc/passwd").read_bytes() + b"\nda2qa:x:231215:231215::/nonexistent:/usr/sbin/nologin\n")
    passwd.chmod(0o644)
    run("mount", "--bind", passwd, "/etc/passwd")
    bin_dir = Path(os.environ["DA2_PG_BIN"]).resolve(strict=True)
    root = Path(tempfile.mkdtemp(prefix="da2-acceptance.", dir="/var/tmp"))
    os.chown(root, uid, uid)
    allocated = root.stat()
    viewer = Path(os.environ["DA2_VIEWER_ROOT"]).resolve(strict=True)
    env = {k: os.environ[k] for k in ("PATH", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE") if k in os.environ}
    env.update(TAIKO_DA2_MODE="acceptance", TAIKO_DA2_RUN_ID=str(uuid4()), NODE_ENV="production")

    def pg(program, *args):
        run("setpriv", "--reuid", str(uid), "--regid", str(uid), "--clear-groups", "--no-new-privs",
            bin_dir / program, *args, cwd=root, env=env, stdout=subprocess.DEVNULL)

    pg("initdb", "-D", "db", "-U", "taiko_db_admin", "--auth-local=peer", "--auth-host=reject",
       "--no-locale", "-E", "UTF8")
    (root / "db/pg_hba.conf").write_text("local all taiko_db_admin peer map=qa\nlocal all all scram-sha-256\n")
    (root / "db/pg_ident.conf").write_text("qa root taiko_db_admin\n")
    pg("pg_ctl", "-D", "db", "-l", "lab.log", "-o",
       f"-k {path} -p {PORT} -c listen_addresses= -c cluster_name={CLUSTER}", "-w", "start")
    try:
        run(bin_dir / "createdb", "-h", path, "-p", str(PORT), "-U", "taiko_db_admin", DATABASE, env=env)
        with closing(psycopg2.connect(host=SOCKET, port=PORT, user="taiko_db_admin", dbname=DATABASE)) as conn:
            prepare(conn)
            prepare(conn)
            with conn, conn.cursor() as cur:
                cur.execute("SELECT system_identifier::text FROM pg_control_system()")
                cluster_id = cur.fetchone()[0]
            for domain in sorted({d for _, domains in BUDGET.values() for d in domains}):
                activate(conn, domain, env["TAIKO_DA2_RUN_ID"])
            provision(conn)
            vault = Path("/run/ciphertext")
            vault.mkdir()
            enroll(conn, vault)
            from da2.db import transaction
            from da2.engine import Engine
            from da2.control_import import _line, _project, _write, KEY
            from da2.engine import fingerprint
            os.environ["TAIKO_DA2_RUN_ID"] = env["TAIKO_DA2_RUN_ID"]
            engine = Engine(conn, "control", "qa-empty-whitelist", "deny-all", "acceptance-1")
            lines = [_line("whitelist", 0, b"{}")]
            rows = {"switch_input": lines}
            check(engine.load(KEY, rows) == "verified")
            with transaction(conn, "control", "loader") as cur:
                _write(cur, engine.run, fingerprint(rows)[1], _project(lines))
            with conn, conn.cursor() as cur:
                cur.execute("SELECT has_database_privilege('taiko_bot',current_database(),'TEMPORARY')")
                check(cur.fetchone() == (False,))
        for name, (_, domains) in BUDGET.items():
            dest = Path("/run") / name
            dest.mkdir()
            key = "da2-" + name
            run("systemd-creds", "decrypt", "--name=" + key, vault / key, dest / key)
            (dest / key).chmod(0o400)
            service = dict(env, CREDENTIALS_DIRECTORY=str(dest), TAIKO_DA2_SERVICE=name)
            if name == "viewer":
                run("node", "--experimental-strip-types", "--input-type=module", "-e", """
import {transaction,closePostgres} from './server/infrastructure/da2/connection.ts';
try {
  for(const domain of process.argv.slice(1)) await transaction(domain,async sql=>{
    const [state] = await sql`SELECT current_setting('transaction_read_only') AS ro`;
    if(state.ro !== 'on') throw Error('not read-only');
  });
} finally { await closePostgres(); }
""", *domains, env=service, cwd=viewer)
            else:
                run(sys.executable, "-c", """
from da2.runtime import session
import sys
for domain in sys.argv[1:]:
    with session(domain) as cur:
        cur.execute("SELECT current_setting('transaction_read_only')")
        if cur.fetchone() != ('on',): raise ValueError('not read-only')
""", *domains, env=service)
            # Independent synthetic credentials and a fresh system ID in the private namespace.
            service.update(TAIKO_DA2_MODE="production", TAIKO_DA2_SYSTEM_ID=cluster_id)
            if name == "viewer":
                probe_args = ["node", "--experimental-strip-types", "--input-type=module", "-e", """
import {transaction,closePostgres} from './server/infrastructure/da2/connection.ts';
import {notifications,unread,marks,badges} from './server/infrastructure/da2/social.ts';
try {
  for(const domain of process.argv.slice(1)) await transaction(domain,async sql=>{
    const [state] = await sql`SELECT current_setting('transaction_read_only') AS ro`;
    if(state.ro !== 'on') throw Error('not read-only');
  });
  if ((await notifications(1,10,0)).total || await unread(1) || (await badges([1])).length)
    throw Error('unexpected fixture');
  for (const type of ['favorite','thread','post']) if ((await marks(type,1,[1])).size)
    throw Error('unexpected marks');
} finally { await closePostgres(); }
""", *domains]
            else:
                probe_args = [sys.executable, "-c", """
from da2.runtime import session
import sys
for domain in sys.argv[1:]:
    with session(domain) as cur:
        cur.execute("SELECT current_setting('transaction_read_only')")
        if cur.fetchone() != ('on',): raise ValueError('not read-only')
""", *domains]
            directory = viewer if name == "viewer" else None
            run(*probe_args, env=service, cwd=directory)
            rejected = subprocess.run(probe_args, env=dict(service, TAIKO_DA2_SYSTEM_ID="1"),
                                      cwd=directory, capture_output=True, timeout=15)
            check(rejected.returncode != 0 and b"system identifier mismatch" in rejected.stderr)
            if os.getenv("DA2_COLD_ROOT") and name == "worker":
                from cold_read import probe as read_probe
                read_probe(service, dest / key, path)
            if os.getenv("DA2_COLD_ROOT") and name in ("bot", "viewer"):
                from cold_services import probe
                print(json.dumps(probe(name, service, viewer)), flush=True)
            (dest / key).unlink()
        from da2.ops import watch
        from unittest.mock import patch
        accounts = {"taiko_" + k: v[0] for k, v in BUDGET.items()}
        with patch.object(watch, "DATA", str(root / "db")), closing(
                psycopg2.connect(host=SOCKET, port=PORT, user="taiko_db_admin", dbname=DATABASE)) as conn:
            with conn, conn.cursor() as cur:
                metrics = watch.inspect(cur, accounts, False)
                check(watch.alarm(metrics) and metrics["app_sessions"] == 0)
                watch.inspect(cur, accounts, True)
            with conn, conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM pg_roles WHERE rolcanlogin AND rolname=ANY(%s)", (list(accounts),))
                check(cur.fetchone() == (0,))
        print(json.dumps({"isolated_logins": len(accounts), "pin_rejections": len(accounts), "fresh_cluster": True, "encrypted": len(BUDGET),
                          "read_only": sum(len(domains) for _, domains in BUDGET.values())}))
    finally:
        pg("pg_ctl", "-D", "db", "-w", "-m", "fast", "stop")
    # Reaching here means every probe and the clean stop succeeded. Preserve failed runs.
    check(root.resolve(strict=True) == root and root.parent == Path("/var/tmp"))
    check(os.path.samestat(allocated, root.lstat()) and root.stat().st_uid == uid)
    check(not (root / "db/postmaster.pid").exists() and shutil.rmtree.avoids_symlink_attacks)
    check(not any((root / "db/pg_tblspc").iterdir()))
    digest = hashlib.sha256()
    for item in sorted(root.rglob("*")):
        check(not item.is_symlink() and not item.is_mount())
        if item.is_file():
            with item.open("rb") as stream:
                digest.update(str(item.relative_to(root)).encode() + b"\0" +
                              hashlib.file_digest(stream, "sha256").digest())
    size = int(subprocess.check_output(["du", "-sB1", root]).split()[0])
    print(json.dumps(dict(path=str(root), bytes=size, sha256=digest.hexdigest(),
                          reason="Owner DA2 Storage item 8, verified synthetic acceptance")), flush=True)
    shutil.rmtree(root)


if __name__ == "__main__":
    main()
