"""Open only the selected service in the QA database for one bounded, private process."""

import subprocess
from uuid import uuid4
from wave3 import require, HERE
from wave3_gate import command, replace, HBA
from wave4 import DB, CLOSED, ROLES, BIN

STEPS = {
    "reconcile": "worker",
    "bind": "viewer",
    "login": "viewer",
    "sync": "viewer",
    "sync-restart": "viewer",
    "moderate": "viewer",
    "revoke": "viewer",
    "refresh": "sync",
    "score": "sync",
    "play": "sync",
    "score-check": "sync",
    "offer": "bot",
    "deliver": "bot",
    "progress": "bot",
    "settle": "timer",
    "buy": "bot",
    "ledger-check": "timer",
    "interrupt": "worker",
    "resume": "worker",
    "redeliver": "worker",
    "cold-bot": "bot",
    "cold-viewer": "viewer",
    "cold-worker": "worker",
    "cold-sync": "sync",
    "cold-timer": "timer",
}


def run(live, qa, step, apply, *, wave5=False, asset=None):
    if wave5:
        from wave5 import DB as database, STEPS as steps
    else:
        database, steps = DB, STEPS
    name = steps[step]
    role = "taiko_" + name
    require(role in ROLES)
    roles = [role, "taiko_sync"] if step == "sync" else [role]
    if wave5 and step == "w5-jobs":
        roles = ["taiko_worker", "taiko_sync", "taiko_timer"]
    if wave5 and step == "w5-resident":
        roles = ["taiko_worker", "taiko_timer"]
    rolelist = ",".join(roles)
    local = (HERE / "production/pg_hba.conf").read_text()
    app = next(line for line in local.splitlines() if "scram-sha-256" in line)
    local = local.replace(app, f"local {database} {rolelist} scram-sha-256").encode()
    require(
        local.splitlines()[2].split() == [b"local", database.encode(), rolelist.encode(), b"scram-sha-256"]
    )
    require(b"local   taiko_da2 " not in local)
    if not apply:
        return
    deny = ";".join(f"ALTER ROLE {r} NOLOGIN" for r in roles)
    timer = "wave4-close-" + uuid4().hex
    subprocess.run(
        [
            "systemd-run",
            "--quiet",
            "--collect",
            "--unit=" + timer,
            "--on-active=360s",
            "--property=User=taiko-pg",
            BIN + "psql",
            "-Xw",
            "-h",
            "/run/taiko-da2-pg",
            "-p",
            "55432",
            "-d",
            database,
            "-U",
            "taiko_db_admin",
            "-c",
            deny,
        ],
        check=True,
    )
    try:
        replace(live, CLOSED, local)
        with qa, qa.cursor() as cur:
            cur.execute("SELECT database,user_name FROM pg_hba_file_rules WHERE auth_method='scram-sha-256'")
            require(cur.fetchall() == [([database], roles)])
            for r in roles:
                cur.execute("ALTER ROLE " + r + " LOGIN")
        if wave5 and step == "w5-resident":
            from wave5 import resident

            result = resident()
        elif wave5 and step == "w5-jobs":
            from wave5 import jobs

            result = jobs(qa)
        else:
            result = (
                sync()
                if step == "sync"
                else subprocess.run(command(name, case=step, asset=asset), stderr=subprocess.DEVNULL)
            )
    finally:
        with qa, qa.cursor() as cur:
            cur.execute(deny)
        if HBA.read_bytes() == local:
            replace(live, local, CLOSED)
        require(HBA.read_bytes() == CLOSED)
        subprocess.run(["systemctl", "stop", timer + ".timer"], check=True)
        with live, live.cursor() as cur:
            cur.execute("""SELECT (SELECT count(*) FROM pg_roles WHERE rolcanlogin),
                   count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND usename<>'taiko_db_admin'""")
            require(cur.fetchone() == (1, 0))
        print("closed NOLOGIN sessions=0")
    if step == "interrupt":
        print("worker exit", result.returncode)
        require(result.returncode == 75)
        with qa, qa.cursor() as cur:
            cur.execute("""SELECT count(*) FROM score.outbox s JOIN portfolio.inbox i
                USING(operation_id,aggregate_id,digest,sequence)
                WHERE s.status='unknown' AND i.producer='score'""")
            require(cur.fetchone() == (1,))
    else:
        require(result.returncode == 0)


def sync():
    import os
    import pwd
    import socket
    import struct
    from pathlib import Path

    path = Path("/run/taiko-da2-wave4-sync.sock")
    require(not os.path.lexists(path))
    viewer = pwd.getpwnam("taiko-viewer")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        inode = path.stat().st_ino
        try:
            path.chmod(0o600)
            os.chown(path, viewer.pw_uid, viewer.pw_gid)
            listener.settimeout(1)
            listener.listen(1)
            proc = subprocess.Popen(command("viewer", case="sync"), stderr=subprocess.DEVNULL)
            while proc.poll() is None:
                try:
                    client, _ = listener.accept()
                except TimeoutError:
                    continue
                with client:
                    _, uid, _ = struct.unpack(
                        "3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                    )
                    require(uid == viewer.pw_uid)
                    client.settimeout(10)
                    with client.makefile("rb") as stream:
                        data = stream.readline(16385)
                    require(len(data) <= 16384 and data.endswith(b"\n"))
                    worker = subprocess.run(
                        command("sync", case="sync-channel"),
                        input=data,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        timeout=43,
                    )
                    if worker.returncode:
                        print("sync failure", worker.returncode)
                    else:
                        require(len(worker.stdout) <= 65536)
                        client.sendall(worker.stdout)
            return proc
        finally:
            require(path.is_socket() and path.stat().st_ino == inode)
            path.unlink()
