"""Keep the one-request Viewer workers ready instead of starting Python for each.

The parent imports the code once and never opens a database connection, reads a
request or starts a thread. Every accepted connection is still served by its own
forked process, which exits afterwards, so no score, credential or cache is
carried from one request to the next. A few children wait in accept() with the
next connection's process (and database session) already prepared.
"""
import gc
import importlib
import os
import select
import signal
import socket
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Service:
    path: str
    entry: str
    limit: int            # concurrent requests, including the waiting children
    spare: int            # children waiting for the next request
    deadline: int         # backstop; the workers set their own shorter alarms
    preload: tuple = ()
    domains: tuple = ()   # sessions verified before the request arrives
    caches: tuple = ()    # public lookups filled while waiting; each is keyed by the catalogue revision
    argv: tuple = ()
    workdir: bool = False  # run inside TAIKO_RUNTIME_ROOT
    private: bool = False  # each request gets its own temporary directory
    quiet: bool = False


SERVICES = {
    "read": Service(
        "/run/taiko-da2-read.sock", "da2.ops.read_worker", limit=6, spare=2, deadline=915,
        preload=("da2.catalog", "da2.slim.repository", "da2.ops.access", "taiko_store.bridge", "taiko_store.daily"),
        domains=("catalog", "score"), argv=("--scope", "taiko-full", "--apply"), quiet=True),
    # Makina reads its published rules while it is imported, so the portfolio
    # reader is left to the request.
    "compute": Service(
        "/run/taiko-da2-compute.sock", "da2.ops.compute_worker", limit=3, spare=1, deadline=130,
        preload=("da2.ops.access", "da2.ops.viewer_charts", "da2.ops.random_b20", "da2.ops.merged_source",
                 "da2.ops.developer_analysis", "taiko_bot.offline.viewer", "taiko_bot.offline.growth_compute",
                 "taiko_bot.offline.recommendation_intelligence", "taiko_bot.portfolio.viewer_contract",
                 "taiko_bot.portfolio.inputs", "taiko_bot.portfolio.acceptance", "matplotlib.pyplot"), workdir=True,
        domains=("catalog",), caches=(
            "taiko_bot.runtime.player.center.duplicate_versions:_group_cache",
            "taiko_bot.runtime.player.center.song_title_showcase:_load_song_lookup",
            "taiko_bot.runtime.player.center.song_title_showcase:_load_api_song_title_relations")),
    # taiko_bot reads its directories while it is imported, so the account sync
    # is loaded by the child, after its private directory is in place.
    "account": Service(
        "/run/taiko-da2-account.sock", "da2.ops.account_worker", limit=32, spare=1, deadline=915,
        preload=("da2.ops.access", "da2.manual", "requests"), domains=("score",), private=True),
}
SCRATCH = "/tmp/da2"


def listener(service):
    """The single stream socket passed by its systemd socket unit."""
    if os.environ.pop("LISTEN_PID", None) != str(os.getpid()) or os.environ.pop("LISTEN_FDS", None) != "1":
        raise ValueError("socket activation required")
    os.environ.pop("LISTEN_FDNAMES", None)
    sock = socket.socket(fileno=3)
    if (sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM or sock.getsockname() != service.path
            or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
        raise ValueError("unexpected socket")
    sock.set_inheritable(False)
    sock.setblocking(False)
    return sock


def prepare(service):
    """Open and verify the child's own session; the request repeats every check."""
    if not service.domains:
        return []
    from da2 import runtime
    from da2.ops import production
    for domain in service.domains:
        with runtime.session(domain, readonly=True):
            pass
    return [connection.fileno() for connection in production.pool().pool._pool]


def fill_caches(service, sock):
    """Load what most requests read first. A request that is already waiting goes first."""
    for name in service.caches:
        if select.select([sock], [], [], 0)[0]:
            return
        module, function = name.split(":")
        getattr(importlib.import_module(module), function)()


def accept(sock, stop, sessions):
    """Wait for one connection. None means that this child is no longer usable."""
    while True:
        ready, _, _ = select.select([sock, stop, *sessions], [], [])
        # PostgreSQL never sends unasked: a readable session was closed.
        if stop in ready or any(fd in ready for fd in sessions):
            return None
        try:
            connection, _ = sock.accept()
        except (BlockingIOError, ConnectionAbortedError):
            continue
        connection.setblocking(True)
        return connection


def private_scratch():
    scratch = f"/tmp/request-{os.getpid()}"
    os.mkdir(scratch, 0o700)
    for name, value in os.environ.items():
        if name.startswith("TAIKO_") and (value == SCRATCH or value.startswith(SCRATCH + "/")):
            os.environ[name] = scratch + value[len(SCRATCH):]
    return scratch


def serve(service, sock, stop, busy):
    """The whole life of one child. Returns its exit status."""
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_DFL)
    signal.set_wakeup_fd(-1)
    if "numpy" in sys.modules:
        sys.modules["numpy"].random.seed()  # `random` reseeds itself after a fork
    try:
        sessions = prepare(service)
        fill_caches(service, sock)
    except Exception as error:
        # Let the request meet the same failure and report it to its caller.
        print("session not prepared:", type(error).__name__, file=sys.stderr, flush=True)
        sessions = []
    connection = accept(sock, stop, sessions)
    if connection is None:
        return 0
    os.write(busy, b"1")
    signal.alarm(service.deadline)
    os.dup2(connection.fileno(), 0)
    os.dup2(connection.fileno(), 1)
    connection.close()
    sock.close()
    if service.quiet:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 2)
        os.close(null)
    scratch = private_scratch() if service.private else None
    sys.argv = [service.entry, *service.argv]
    try:
        status = importlib.import_module(service.entry).main() or 0
    except SystemExit as error:
        status = error.code if isinstance(error.code, int) else int(error.code is not None)
    except Exception as error:
        frames = traceback.extract_tb(error.__traceback__)[-8:]
        print(type(error).__name__, [(Path(f.filename).name, f.lineno) for f in frames], file=sys.stderr)
        status = 1
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    if scratch:
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)
    return status


class Parent:
    def __init__(self, name):
        self.name, self.service = name, SERVICES[name]
        self.children = {}  # pipe -> [pid, serving, started]
        self.stopping = False
        self.pause = 0.0

    def preload(self):
        if self.service.workdir:
            root = os.environ["TAIKO_RUNTIME_ROOT"]
            os.makedirs(root, mode=0o700, exist_ok=True)
            os.chdir(root)
        for module in (self.service.entry, *self.service.preload):
            importlib.import_module(module)
        from da2.ops import production
        import threading
        if production._pool is not None or threading.active_count() != 1:
            raise RuntimeError("a preloaded module opened a session or started a thread")
        gc.collect()
        gc.freeze()  # keep the shared pages shared

    def fork(self, sock, stop):
        ours, theirs = os.pipe()
        pid = os.fork()
        if pid:
            os.close(theirs)
            self.children[ours] = [pid, False, time.monotonic()]
            return
        status = 1
        try:
            os.close(ours)
            for pipe in self.children:
                os.close(pipe)
            os.close(self.stop)
            status = serve(self.service, sock, stop, theirs)
        except BaseException:
            traceback.print_exc()
        finally:
            os._exit(status & 0xFF if isinstance(status, int) else 1)

    def fill(self, sock, stop):
        waiting = sum(not serving for _, serving, _ in self.children.values())
        while (not self.stopping and time.monotonic() >= self.pause
               and waiting < self.service.spare and len(self.children) < self.service.limit):
            self.fork(sock, stop)
            waiting += 1

    def update(self, pipe):
        child = self.children[pipe]
        if os.read(pipe, 1):
            child[1] = True
            return
        os.close(pipe)
        del self.children[pipe]
        _, status = os.waitpid(child[0], 0)
        if not child[1] and time.monotonic() - child[2] < 1:
            self.pause = time.monotonic() + 1  # it never became ready
        if os.WIFSIGNALED(status):
            print(self.name, "request ended by signal", os.WTERMSIG(status), file=sys.stderr, flush=True)

    def run(self):
        sock = listener(self.service)
        self.preload()
        stop, self.stop = os.pipe()
        wake, wakeup = os.pipe()
        for fd in (wake, wakeup):
            os.set_blocking(fd, False)
        signal.set_wakeup_fd(wakeup)
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stopping", True))
        print("ready", self.name, self.service.spare, "of", self.service.limit, flush=True)
        while True:
            self.fill(sock, stop)
            if self.stopping and self.stop is not None:
                # Waiting children leave now; requests in progress are finished.
                os.close(self.stop)
                self.stop = None
                sock.close()
            if self.stopping and not self.children:
                return
            timeout = max(0.05, self.pause - time.monotonic()) if self.pause > time.monotonic() else None
            for fd in select.select([wake, *self.children], [], [], timeout)[0]:
                if fd == wake:
                    try:
                        os.read(wake, 64)
                    except BlockingIOError:
                        pass
                else:
                    self.update(fd)


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in SERVICES or os.geteuid() == 0:
        raise SystemExit(64)
    Parent(sys.argv[1]).run()


if __name__ == "__main__":
    main()
