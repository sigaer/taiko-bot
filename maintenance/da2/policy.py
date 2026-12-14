"""Closed scope. Evidence names are files, never commands."""
from hashlib import sha256
from pathlib import Path
import re

SCOPE = "taiko-full"
DOMAINS = ("Score Portfolio Practice Makina Identity Product Catalog Rating Compute "
           "Community UGC Annual Admin Control Worker").split()
TIMERS = ("taiko-storage-maintenance.timer", "taiko-tmp-cleanup.timer")
SONG = "taiko-song-update.service"
LOCAL = ("openclaw-taiko-read.socket", "openclaw-taiko-chart-adapter.service")
API = ("taiko-public-api.service", "taiko-sync-receiver.service", "taiko-viewer-bridge.service")
MAINS = ("taiko-bot.service", "taiko-viewer.service")
ORDER = TIMERS + (SONG,) + LOCAL + API + MAINS
INTERNAL = tuple("taiko-da2@" + name + ".service" for name in ("bot", "viewer", "worker", "timer", "sync"))
WATCH = INTERNAL + ("taiko-da2-read.socket", "taiko-da2-compute.socket", "taiko-forum.service", "taiko-qq-delivery-probe-cleanup.timer",
         "taiko-qq-delivery-probe-cleanup.service", "taiko-storage-maintenance.service",
         "taiko-tmp-cleanup.service")
SHARED = ("nginx.service", "mysqld.service", "cron.service")
PORTS = {MAINS[0]: 37564, MAINS[1]: 3100, API[0]: 9999, API[1]: 3102,
         API[2]: 37565, LOCAL[1]: 18794}
# Each step consumes independent evidence. No arbitrary script paths, unit arguments or shell.
GATES = {
    "preflight": "owner inventory restore-pins shared-boundaries pg-readiness",
    "close-edge": "edge-rules-tested owner-edge",
    "edge": "maintenance-503 bypass-blocked miku-both-ports callbacks-held",
    "admission": "tasks-held cli-locked embedded-paused shared-writers-held",
    "drain": "requests-empty uploads-empty queues-sealed unknown-resolved",
    "hold-cron": "cron-review",
    "schedule": "cron-held no-active-job",
    "workers": "embedded-idle transient-empty portfolio-idle",
    "mains": "worker-exit drain-recheck",
    "freeze": "legacy-fenced remote-fenced writer-audit accounts cwd-review",
    "snapshot": "watermarks source-stable accounts cwd-review",
    "delta": "reconciliation rebuild no-external-effects accounts cwd-review",
    "postgres": "wal-pitr pool-rbac production-target accounts cwd-review",
    "repositories": "repositories-only no-legacy-io disabled-background",
    "identity": "auth-revocation identity-quarantine",
    "scores": "sync-receipts score-replay",
    "growth": "portfolio-practice-ledger",
    "web": "api-web-isolated",
    "workers-up": "worker-canary no-duplicate-effects",
    "timers": "catchup-reviewed cron-replacement",
    "traffic": "all-healthy unknown-resolved callbacks-canary release-authority",
    "verify-live": "full-traffic legacy-still-fenced alarms-clear",
    "hold": "owner",
    "reclose": "owner maintenance-503 bypass-blocked miku-both-ports callbacks-held tasks-held drain-recheck cron-held",
    "isolate": "pg-writes-fenced pg-sessions-zero post-cut-ledger",
    "reconcile": "unknown-resolved reverse-verified legacy-parity restore-pins",
    "legacy": "pg-still-fenced legacy-connection restored-versions embedded-paused",
    "resume": "legacy-canary catchup-reviewed",
    "restore-cron": "legacy-backup-approved",
    "reopen": "cron-restored callbacks-canary release-authority",
    "verify-old": "full-traffic pg-still-fenced alarms-clear",
}
FORWARD = tuple(GATES)[:list(GATES).index("hold")]
BACK = tuple(GATES)[len(FORWARD):]
STOP = {"schedule": TIMERS + (SONG,), "workers": LOCAL + API,
        "mains": MAINS, "reclose": ORDER}
START = {"scores": (API[1],), "growth": (API[2],), "web": (API[0], MAINS[1]),
         "workers-up": (MAINS[0], LOCAL[1], LOCAL[0]), "timers": (SONG,) + TIMERS,
         "legacy": (API[1], API[2], API[0], MAINS[1], MAINS[0], LOCAL[1], LOCAL[0]),
         "resume": (SONG,) + TIMERS}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def is_hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def package_id():
    here = Path(__file__).resolve().parent
    return digest(b"".join(p.name.encode() + b"\0" + p.read_bytes()
                           for p in sorted({*here.glob("*.py"), *here.glob("edge/*.inc"),
                                            *here.glob("wave5_*"), here / "production/wave5_support.sql"})))


def allowed(previous, step):
    if step == "hold":
        return previous is not None and previous != "verify-old"
    for route in (FORWARD, BACK):
        if step in route:
            i = route.index(step)
            return previous == (route[i - 1] if i else None)
    return False
