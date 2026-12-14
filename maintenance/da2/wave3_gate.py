"""Window-scoped login lease with fail-closed timeout and private transient units."""

import os
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import uuid4

from da2.ops.access import BUDGET
from wave3 import HERE, RUN, require
from wave3_verify import reconcile, verify_grants, ENV

BASE = Path("/opt/taiko-da2/wave3-1214")
HBA = Path("/etc/taiko-da2/pg_hba.conf")


def replace(conn, before, after):
    require(HBA.read_bytes() == before and not HBA.is_symlink())
    with tempfile.NamedTemporaryFile(dir=HBA.parent, delete=False) as f:
        f.write(after)
        f.flush()
        os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())
    os.replace(f.name, HBA)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_reload_conf()")
        require(cur.fetchone() == (True,))
        cur.execute("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL")
        require(cur.fetchone() == (0,))
    time.sleep(0.3)


def command(name, cold=False, bridge=False, *, case=None, asset=None):
    stem = "da2-" + name
    unit = "wave3-" + name + "-" + uuid4().hex
    root = "/tmp/da2"
    props = [
        "User=taiko-" + name,
        "SupplementaryGroups=taiko-db",
        "NoNewPrivileges=yes",
        "PrivateNetwork=yes",
        "PrivateTmp=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "LimitCORE=0",
        "RuntimeMaxSec=330",
        "UMask=0077",
        "WorkingDirectory=/tmp",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK",
        "InaccessiblePaths=-/run/mysqld -/tmp/mysql.sock -/etc/taiko-runtime.env -/etc/taiko-viewer.env",
        "EnvironmentFile=/etc/taiko-da2/instance.env",
        "EnvironmentFile=" + str(ENV),
        "LoadCredentialEncrypted=" + stem + ":/etc/credstore.encrypted/taiko-da2/" + stem,
    ]
    env = [
        "TAIKO_DA2_MODE=production",
        "TAIKO_DA2_SERVICE=" + name,
        "NODE_ENV=production",
        "NITRO_HOST=127.0.0.1",
        "HOST=127.0.0.1",
        "TAIKO_SONG_PROFILE=center",
        "TAIKO_RUNTIME_ROOT=" + root,
        "TAIKO_BOT_ROOT=" + root,
        "TAIKO_CENTER_ROOT=" + root,
        "TAIKO_OFFLINE_ROOT=" + root,
        "TZ=Asia/Shanghai",
        "PORT=37564",
        "NITRO_PORT=37565",
        "HOME=/tmp",
        "QQ_MARKDOWN_IMAGE_CACHE_DIR=/tmp/da2/markdown",
    ]
    python = ["/opt/taiko-da2/current/bin/python", "-IBu"]
    if name == "sync" and not case:
        env.append("TAIKO_DA2_PROBE=rollback")
    if case and case.startswith("w5-"):
        from wave5 import BASE as trial, RUN as run, SECRET, STEPS

        require(STEPS[case] == name)
        props.remove("EnvironmentFile=" + str(ENV))
        unit = "wave5-" + name + "-" + uuid4().hex
        env.extend(
            [
                "TAIKO_DA2_WRITE_TRIAL=wave5",
                "TAIKO_DA2_RUN_ID=" + run,
                "DA2_CASE=" + case,
                "TAIKO_RUNTIME_ENV_FILE=/dev/null",
                "OPENBLAS_NUM_THREADS=1",
            ]
        )
        if name == "viewer":
            env.append("TAIKO_OPEN_RESOURCE_DIR=/run/taiko-public/packages")
            for name in (
                "core-assets",
                "cover-assets",
                "dress-assets",
                "nameplate-assets",
                "fumens-assets",
                "fumens-renamed",
                "assets",
            ):
                file = "taiko-bot-" + name + ".zip"
                props.append(
                    "BindReadOnlyPaths=/home/sigaer/taiko-open-resources/"
                    + file
                    + ":/run/taiko-public/packages/"
                    + file
                )
            source = "/home/sigaer/git/ESE_autosync"
            if case == "w5-sample":
                require(asset is not None and asset.parent == SECRET.parent and asset.resolve() == asset)
                source = str(asset)
            props.extend(
                [
                    "LoadCredential=qa-password:" + str(SECRET),
                    "BindReadOnlyPaths=" + source + ":/run/taiko-public/ese",
                    "BindReadOnlyPaths=/home/sigaer/taiko/assets/catalog_sources/ourtaiko:/run/taiko-public/ourtaiko",
                    "InaccessiblePaths=-/run/taiko-public/ese/.git",
                ]
            )

            cmd = ["/usr/bin/python3", "-IBu", str(trial / "ops/wave5_browser.py")]
        else:
            cmd = python + [str(trial / "ops/wave5_jobs.py")]
    elif case:
        from wave4 import BASE as trial, RUN as run, SECRET

        props.remove("EnvironmentFile=" + str(ENV))
        unit = "wave4-" + name + "-" + uuid4().hex
        if case in ("login", "cold-viewer"):
            props.append("LoadCredential=qa-password:" + str(SECRET))
        env.extend(
            [
                "TAIKO_DA2_WRITE_TRIAL=wave4",
                "TAIKO_DA2_RUN_ID=" + run,
                "DA2_CASE=" + case,
                "TAIKO_RUNTIME_ENV_FILE=/dev/null",
                "OPENBLAS_NUM_THREADS=1",
            ]
        )
        cmd = python + [str(trial / "ops/wave4_probe.py")]
    elif bridge and name == "worker":
        cmd = python + [
            "-c",
            f"import sys;sys.path[:0]={[str(BASE / 'bot'), str(BASE / 'lib')]!r};from da2.ops.read_worker import main;sys.exit(main())",
        ]
    elif bridge and name == "viewer":
        cmd = [str(BASE / "node"), str(BASE / "viewer/scripts/da2-read-wave3.mjs")]
    elif cold:
        cmd = python + [str(BASE / "ops/wave3_cold.py")]
    elif name == "viewer":
        env.append("TAIKO_DA2_PROBE=rollback")
        cmd = [str(BASE / "node"), str(BASE / "viewer/scripts/da2-wave3.mjs")]
    else:
        cmd = python + [str(BASE / "ops/wave3_probe.py")]
    return (
        ["systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--unit=" + unit]
        + ["--property=" + v for v in props]
        + ["--setenv=" + v for v in env]
        + cmd
        + ["--scope", "taiko-full", "--apply"]
    )


def run(conn, apply, services):
    services = services or list(BUDGET)
    require(set(services) <= set(BUDGET) | {"cold", "bridge"})
    names = [
        s
        for s in BUDGET
        if s in services
        or ("bridge" in services and s in ("viewer", "worker"))
        or ("cold" in services and s in ("bot", "viewer"))
    ]
    closed = (HERE / "production/pg_hba.bootstrap").read_bytes()
    local = (HERE / "production/pg_hba.conf").read_bytes()
    require(
        ENV.is_file() and not ENV.is_symlink() and ENV.stat().st_uid == 0 and not ENV.stat().st_mode & 0o077
    )
    require(HBA.read_bytes() == closed and ENV.read_text() == "TAIKO_DA2_RUN_ID=" + RUN + "\n")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(200214)")
        require(cur.fetchone() == (True,))
        reconcile(cur)
        verify_grants(cur)
    print("lease", names)
    if not apply:
        return
    deny = " ".join("ALTER ROLE taiko_" + name + " NOLOGIN;" for name in names)
    timer = "wave3-expire-" + uuid4().hex
    subprocess.run(
        [
            "systemd-run",
            "--quiet",
            "--collect",
            "--unit=" + timer,
            "--on-active=390s",
            "--property=User=taiko-pg",
            "/opt/taiko-pg/16.16/bin/psql",
            "-Xw",
            "-h",
            "/run/taiko-da2-pg",
            "-p",
            "55432",
            "-d",
            "taiko_da2",
            "-U",
            "taiko_db_admin",
            "-c",
            deny,
        ],
        check=True,
    )
    try:
        replace(conn, closed, local)
        with conn, conn.cursor() as cur:
            for name in names:
                cur.execute("ALTER ROLE taiko_" + name + " LOGIN")
        jobs = [(s, subprocess.Popen(command(s), stderr=subprocess.DEVNULL)) for s in names if s in services]
        if "cold" in services:
            for s in ("bot", "viewer"):
                jobs.append((s + "-cold", subprocess.Popen(command(s, True), stderr=subprocess.DEVNULL)))
        if "bridge" in services:
            jobs.extend(bridge())
        results = {s: p.wait() for s, p in jobs}
        print("results", results)
    finally:
        with conn, conn.cursor() as cur:
            cur.execute(deny)
        replace(conn, local, closed)
        subprocess.run(["systemctl", "stop", timer + ".timer"], check=True)
        with conn, conn.cursor() as cur:
            cur.execute("""SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'
                            AND usename<>'taiko_db_admin'""")
            require(cur.fetchone() == (0,))
            cur.execute("SELECT count(*) FROM pg_roles WHERE rolcanlogin")
            require(cur.fetchone() == (1,))
            print("gate closed, app sessions 0")
    require(all(v == 0 for v in results.values()))


def bridge():
    """One private viewer peer, one socket-activated score reader. No persistent unit."""
    import pwd
    import socket
    import struct

    path = Path("/run/taiko-da2-read.sock")
    require(not os.path.lexists(path))
    user = pwd.getpwnam("taiko-viewer")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        inode = path.stat().st_ino
        try:
            path.chmod(0o600)
            os.chown(path, user.pw_uid, user.pw_gid)
            server.settimeout(20)
            server.listen(1)
            viewer = subprocess.Popen(command("viewer", bridge=True), stderr=subprocess.DEVNULL)
            client, _ = server.accept()
            with client:
                _, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                require(uid == user.pw_uid)
                worker = subprocess.Popen(
                    command("worker", bridge=True), stdin=client, stdout=client, stderr=subprocess.DEVNULL
                )
            return [("bridge-client", viewer), ("bridge-worker", worker)]
        finally:
            require(path.is_socket() and path.stat().st_ino == inode)
            path.unlink()
