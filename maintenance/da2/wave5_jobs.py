"""Bounded service processes on real roles. No public or legacy transport."""

import argparse, json, os, pwd, sys, time, traceback
from pathlib import Path
from uuid import uuid5, UUID

BASE = Path("/opt/taiko-da2/wave5-1214")
sys.path[:0] = [str(BASE / s) for s in ("bot", "lib", "ops")]
RUN = "b19487b5-992e-466c-8851-c7fab839db21"


def require(value):
    if not value:
        raise ValueError("scope")


def produce():
    from taiko_store import PublicationStore

    # No public acquisition. Two unbound, independent test sources must reach the observer automatically.
    for player in ("95000055001", "95000055002"):
        store = PublicationStore(Path("/nonexistent/da2"), player)
        payload = dict(
            songs=[dict(song_no=1156, level=4, high_score=880000, stage_cnt=1, clear_cnt=1)],
            _meta=dict(
                source="wahlap",
                source_account=player,
                merge_topology=[],
                synced_at="2026-12-14T00:00:00+00:00",
            ),
        )
        with store.exclusive():
            store.commit(
                {"current": json.dumps(payload, separators=(",", ":")).encode()},
                transaction_id=uuid5(UUID(RUN), player).hex,
            )
    print("private upstream fixture committed two sources", flush=True)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        return
    service = os.environ["TAIKO_DA2_SERVICE"]
    require(service in ("timer", "worker", "sync") and os.getuid() == pwd.getpwnam("taiko-" + service).pw_uid)
    require(
        os.environ["DA2_CASE"] in ("w5-" + service, "w5-loop-" + service)
        and os.environ["TAIKO_DA2_RUN_ID"] == RUN
        and sys.flags.isolated
    )
    require(os.environ["TAIKO_DA2_WRITE_TRIAL"] == "wave5" and Path("/etc/taiko-da2/maintenance").exists())
    require(
        not os.access("/home/sigaer", os.X_OK)
        and not os.access("/run/mysqld", os.X_OK)
        and not os.access("/tmp/mysql.sock", os.F_OK)
        and set(os.listdir("/sys/class/net")) == {"lo"}
    )
    from da2.ops.production import target, settings

    require(settings()[0] == service and target() == "taiko_da2_wave5")
    from legacy_guard import guard

    sys.addaudithook(guard)
    if os.environ["DA2_CASE"] == "w5-loop-" + service:
        from da2.ops.publication_pump import serve
        import signal, subprocess

        # Parent supervises only this private foreground process.
        if os.environ.get("DA2_LOOP_CHILD") == "1":

            def ready(done, bad):
                require((done, bad) == (0, 0))
                print("idle", flush=True)

            serve(service, ready)
            print("stopped", flush=True)
            return
        for attempt in (1, 2):
            with subprocess.Popen(
                [sys.executable, "-IBu", __file__, "--scope", "taiko-full", "--apply"],
                env=dict(os.environ, DA2_LOOP_CHILD="1"),
                stdout=subprocess.PIPE,
                text=True,
            ) as process:
                try:
                    for _ in range(2 if attempt == 1 else 1):
                        require(process.stdout.readline() == "idle\n")
                    process.send_signal(signal.SIGTERM)
                    require(process.wait(timeout=10) == 0 and process.stdout.read() == "stopped\n")
                    print(service, "boot", attempt, "idle, SIGTERM graceful", flush=True)
                finally:
                    if process.poll() is None:
                        process.kill()
        return
    if service == "sync":
        return produce()
    from da2.ops.publication_pump import transfer_batch, observe_batch

    interval = 1
    if service == "timer":
        from da2.control import schedule

        h, m, zone, interval = schedule()
        require((h, m, zone, interval) == (9, 42, "Asia/Shanghai", 30))
    drain = transfer_batch if service == "timer" else observe_batch
    end = time.monotonic() + 72
    passes = completed = 0
    while time.monotonic() < end:
        n, bad = drain()
        passes += 1
        completed += n
        if n or passes == 1:
            print(service, "pass", passes, "completed", n, "deferred", bad, flush=True)
        if completed == 2 and passes > 1:
            require(drain() == (0, 0))
            print(service, "drained automatically, next pass empty", flush=True)
            return
        time.sleep(interval)
    raise TimeoutError("queue incomplete")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(
            "HOLD",
            type(error).__name__,
            getattr(error, "pgcode", None),
            [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(error.__traceback__)[-6:]],
        )
        sys.exit(1)
