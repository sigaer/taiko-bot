"""Per-step owner receipts and a locked local progress journal."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import time
from datetime import datetime, timezone

import host
import fences
from evidence import check_delta, check_marks, check_rollback, decode, instant
from policy import (GATES, SCOPE, ORDER, START, STOP, FORWARD, BACK, allowed, digest,
                    package_id, require, is_hash)

BASE = Path("/run/taiko-da2")
ZERO = "0" * 64


def private(path, directory=False):
    info = path.lstat()
    require(path.resolve(strict=True) == path and info.st_uid == 0 and
            stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600) and
            (stat.S_ISDIR(info.st_mode) if directory else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 1048576),
            "unsafe receipt path")


def read(path):
    private(path)
    return path.read_bytes()


def identity(window, step, scope, previous):
    return dict(scope=SCOPE, window=window, step=step, boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                host=os.uname().nodename, package=package_id(), units=scope, previous=previous)


def validate(receipt, expected, artifacts):
    require(all(receipt[k] == v for k, v in expected.items()), "wrong host, package, units, step or predecessor")
    require(receipt["decision"] == "OWNER_APPROVED" and is_hash(receipt["owner_record"]),
            "missing owner decision")
    require(receipt["issued"] <= time.time() < receipt["expires"] <= receipt["issued"] + 900,
            "stale authorization")
    keys = set(GATES[expected["step"]].split())
    require(keys == set(receipt["checks"]) == set(artifacts), "incomplete evidence")
    for key, data in artifacts.items():
        require(data.strip() and receipt["checks"][key] == digest(data), "evidence digest " + key)


def append(root, state):
    tmp = root / "checkpoint.new"
    with open(tmp, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
        f.write(json.dumps(state, sort_keys=True).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, root / "checkpoint")


def expected_active(step):
    active = set(ORDER) if step in FORWARD else set()
    for s in FORWARD if step in FORWARD else BACK:
        active.difference_update(STOP.get(s, ()))
        active.update(START.get(s, ()))
        if s == step:
            return active
    raise ValueError("unknown step")


def match_services(step):
    units = host.status()
    host.safe(units)
    expected = expected_active(step)
    for unit in ORDER:
        require(units[unit]["ActiveState"] == ("active" if unit in expected else "inactive"),
                unit + " unexpected activation state")


def execute(root, window, step):
    checkpoint = root / "checkpoint"
    state = decode(read(checkpoint)) if checkpoint.exists() else {"step": None, "previous": ZERO}
    require(allowed(state["step"], step), "out of order")
    require(state.get("pending", step) == step or step == "hold", "unfinished transition")
    units = host.status()
    host.safe(units)
    scope = host.scope_id(units)
    expected = identity(window, step, scope, state["previous"])
    approval = read(root / (step + ".approval"))
    proof = {k: read(root / (step + "." + k)) for k in GATES[step].split()}
    validate(decode(approval), expected, proof)
    require(state.get("package", expected["package"]) == expected["package"], "package changed")
    state["package"] = expected["package"]
    if step not in ("hold", "reclose") and "pending" not in state:
        match_services(state["step"] or "preflight")
    if step in ("schedule", "workers", "mains", "reclose"):
        require(not os.path.lexists(host.CRON), "hold the dedicated cron first")
    if step in ("freeze", "snapshot", "delta", "postgres"):
        config = decode(read(root / "observer.json"))
        require(decode(proof["accounts"]) == {k: config[k] for k in ("users", "observer", "server_uuid")},
                "DB observer scope")
        host.frozen(config, decode(proof["cwd-review"]))
    if step == "snapshot":
        check_marks(proof["watermarks"], window, instant(state["frozen"]))
        state["snapshot"] = digest(proof["watermarks"])
    if step == "delta":
        raw = read(root / "snapshot.watermarks")
        require(digest(raw) == state["snapshot"], "source changed")
        marks = check_marks(raw, window, instant(state["frozen"]))
        check_delta(proof["reconciliation"], marks, raw, window)
    if step == "reconcile":
        check_rollback(decode(proof["legacy-parity"]), window)
    if step in ("traffic", "verify-live"):
        require(not os.path.lexists(host.CRON), "legacy cron must remain retired")
    if step in ("reopen", "verify-old"):
        require(host.CRON.is_file() and digest(host.CRON.read_bytes()) == state["cron"], "cron drift")
    if step == "preflight":
        require(not os.path.lexists(fences.HELD) and host.CRON.lstat().st_nlink == 1, "preflight cron")
        state["cron"] = fences.check_cron(host.CRON)
    validate(decode(approval), expected, proof)
    if step not in ("preflight", "close-edge", "hold", "verify-live", "verify-old", "traffic", "reopen"):
        require(not os.path.lexists(fences.OPEN), "maintenance edge not closed")
    if step in ("close-edge", "hold"):
        fences.edge(False)
        if step == "hold":
            fences.cron(True, state["cron"])
    if step in ("hold-cron", "restore-cron"):
        fences.cron(step == "hold-cron", state["cron"])
    if step in START or step in STOP:
        append(root, dict(state, pending=step))
        host.transition(step, scope)
    if step != "hold":
        match_services(step)
    if step in ("traffic", "reopen"):
        fences.edge(True)
    if step in ("verify-live", "verify-old"):
        require(fences.OPEN.is_file(), "edge closed")
    if step == "freeze":
        state["frozen"] = datetime.now(timezone.utc).isoformat()
    state.pop("pending", None)
    state.update(step=step, previous=digest(approval))
    append(root, state)
    return state


def apply(window, step):
    require(os.geteuid() == 0 and re.fullmatch("DA2-[0-9]{8}-[a-z0-9]{8}", window), "window")
    root = BASE / window
    private(BASE, True)
    private(root, True)
    lock = os.open(BASE, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(set(BASE.iterdir()) == {root}, "multiple windows")
        return execute(root, window, step)
    finally:
        os.close(lock)
