"""Project only public PG data to the existing sandboxed Makina parser."""
import json
import os
from pathlib import Path
import pwd
import select
import signal
import socket
import subprocess
import sys
import tempfile

PARSER = Path("/opt/openclaw-taiko/chart-adapter/releases/performance-r0-20261202")
TOOLS = PARSER / "integrations/parser"
sys.path.insert(0, str(TOOLS))
from review_service import CONFIG, ROOTS, groups

CATALOG = "/run/taiko-da2-makina-catalog.sock"
FILES = ["song_data.json", "song_alias.json", "song_id2tjapath.json"]
STOP = False
DA2_ESE = os.environ.get("TAIKO_MAKINA_DA2_ESE") == "1"
ESE_ROOT = Path("/opt/taiko-da2/runtime/charts/ese")
LEGACY_ESE = Path("/home/sigaer/git/ESE_autosync")
ESE_REVISION = Path("/opt/taiko-da2/ese-published/revision")


def ese_stamp():
    if not DA2_ESE:
        return None
    # A bind mount pins its source. Restart the unit to rebind after a root swap.
    if not LEGACY_ESE.samefile(ESE_ROOT) or not os.statvfs(LEGACY_ESE).f_flag & os.ST_RDONLY:
        raise RuntimeError("Expected read-only Makina mount of published ESE")
    # ese_refresh atomically replaces this marker after installing individual files.
    marker = ESE_REVISION.stat()
    return marker.st_dev, marker.st_ino, marker.st_mtime_ns


def generation(stream, destination=None):
    revision = ese_stamp()
    stream.write(b"chart\n" if destination else b"stamp\n")
    stream.flush()
    metadata = json.loads(stream.readline(4096))
    if [name for name, _, _ in metadata] != FILES:
        raise ValueError("Unexpected chart catalog")
    if destination:
        for name, _, size in metadata:
            if not 0 < size <= 16 << 20:
                raise ValueError("Unbounded chart catalog")
            raw = stream.read(size)
            if len(raw) != size or not isinstance(json.loads(raw), (list, dict)):
                raise ValueError("Invalid chart catalog")
            target = destination / name
            target.write_bytes(raw)
            target.chmod(0o644)
    if revision != ese_stamp():
        return None
    return revision, metadata, [(s.st_dev, s.st_ino) for root in ROOTS for s in [root.stat()]]


def launch(root, projected, policy):
    identity = pwd.getpwnam("taiko-tja-read")
    env = dict(PATH="/usr/sbin:/usr/bin:/bin", PYTHONPATH="/app:/deps", LANG="C.UTF-8",
               TAIKO_POLICY_FD=str(policy), TAIKO_REVIEW_PORT="18794",
               TAIKO_READONLY_QQ_GROUPS=groups(CONFIG),
               TAIKO_READONLY_BEARER=os.environ["TAIKO_READONLY_BEARER"])
    return subprocess.Popen([
        "unshare", "--mount", "--pid", "--fork", "--kill-child", "--propagation", "private",
        "/bin/bash", TOOLS / "production_namespace.sh", root, PARSER,
        *(PARSER / "runtime" / name for name in ("bundle", "pwsh", "deps")),
        str(identity.pw_uid), str(identity.pw_gid), projected,
    ], env=env, pass_fds=(policy,))


def supervise(stream, projected, root):
    current = generation(stream, Path(projected))
    if current is None:
        return
    server, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with server, child:
        proc = launch(root, projected, child.fileno())
        child.close()
        initfd = None
        try:
            while not STOP and proc.poll() is None:
                # Preserve the original child PID namespace shutdown semantics.
                if initfd is None:
                    children = Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
                    try:
                        pids = children.read_text().split()
                        if pids:
                            initfd = os.pidfd_open(int(pids[0]))
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                ready = select.select([server], [], [], 1)[0]
                if ready and server.recv(2) != b"?":
                    break
                # The parser asks both before evaluation and before sending its
                # reply. An unavailable PG snapshot always closes this channel.
                valid = generation(stream) == current
                if ready:
                    server.sendall((groups(CONFIG) if valid else "").encode() or b"-")
                if not valid:
                    return
            if not STOP:
                raise RuntimeError("Isolated chart adapter exited")
        finally:
            if initfd is not None:
                try:
                    signal.pidfd_send_signal(initfd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                finally:
                    os.close(initfd)
            elif proc.poll() is None:
                proc.kill()
            proc.wait()


def main():
    def stop(*_):
        global STOP
        STOP = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(10)
        conn.connect(CATALOG)
        with conn.makefile("rwb") as stream:
            while not STOP:
                with tempfile.TemporaryDirectory(prefix="taiko-public-catalog-") as projected, \
                        tempfile.TemporaryDirectory(prefix="taiko-public-view-") as root:
                    supervise(stream, projected, root)


if __name__ == "__main__":
    main()
