"""Scoped production entry. No force flag, no credential output and no public switch."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from policy import require, SCOPE, GATES, START
from wave3 import PIN

BASE = Path("/opt/taiko-da2/wave5-1214")
import host

LAYERS = ("postgres", "repositories", "identity", "scores", "growth", "web", "workers-up", "timers")
HOLD = Path("/etc/taiko-da2/maintenance")


def authorized_build():
    # Existing window receipts separately pin the unit files and release.
    blocked = []
    for step in LAYERS:
        for target in START.get(step, ()):
            unit = target.removesuffix(".timer") + ".service" if target.endswith(".timer") else target
            if not unit.endswith(".service"):
                continue
            exe = host.command(host.CTL, "show", unit, "-p", "ExecStart", "--value")
            user = host.command(host.CTL, "show", unit, "-p", "User", "--value").strip()
            role = {
                "taiko-bot.service": "taiko-bot",
                "taiko-viewer.service": "taiko-viewer",
                "taiko-sync-receiver.service": "taiko-sync",
            }.get(unit)
            if (
                not exe.strip()
                or user in ("", "root", "0")
                or (role and role != user)
                or any(x in exe for x in ("/wave5-", "/wave4-", "/wave3-", "/home/sigaer/taiko/"))
            ):
                blocked.append(unit)
    require(not blocked, "unaccepted service identities or entries " + ", ".join(blocked))


def restore(apply):
    import collect

    collect.check()
    require(HOLD.is_file() and not HOLD.is_symlink(), "maintenance required")
    require(
        Path("/etc/taiko-da2/pg_hba.conf").read_bytes()
        == (HERE / "production/pg_hba.bootstrap").read_bytes(),
        "HBA not closed",
    )
    for item in ("restore_probe", "local_backup"):
        path = Path("da2/ops") / (item + ".py")
        src = (HERE.parents[1] / path).read_bytes()
        installed = (BASE / "bot" / path).read_bytes()
        require(src == installed, "restore code mismatch")
        print(item, hashlib.sha256(src).hexdigest())
    # A named restore point and WAL switch only, never promote or replace the main instance.
    cmd = [
        "/usr/bin/unshare",
        "--net",
        "/usr/sbin/runuser",
        "-u",
        "taiko-pg",
        "--",
        "/usr/bin/env",
        "-i",
        "PATH=/opt/taiko-pg/16.16/bin:/usr/bin:/bin",
        "/opt/taiko-da2/current/bin/python",
        "-IBu",
        "-c",
        f"import runpy,sys;sys.path.insert(0,{str(BASE / 'bot')!r});runpy.run_module('da2.ops.local_backup',run_name='__main__')",
        "--scope",
        SCOPE,
        "--system-id",
        PIN,
        "--verify",
    ]
    if apply:
        cmd.extend(["--compare-runtime", "--apply"])
    else:
        cmd.append("--dry-run")
    subprocess.run(cmd, cwd="/", check=True)


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("action", choices=["start", "restore"])
    p.add_argument("--scope", choices=[SCOPE], required=True)
    p.add_argument("--step", choices=LAYERS)
    p.add_argument("--window")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    a = p.parse_args()
    require(
        sys.flags.isolated and os.geteuid() == 0 and os.getuid() == 0,
        "isolated administrative interpreter required",
    )
    if a.action == "restore":
        require(not a.step and not a.window, "unexpected action")
        restore(a.apply)
        return
    for step in LAYERS:
        if not a.step or a.step == step:
            print(step, "checks", GATES[step], "units", *START.get(step, ()))
    if not a.apply:
        authorized_build()
        return
    require(a.window and a.step, "explicit approved window and one layer required")
    authorized_build()
    if a.step == "postgres":
        subprocess.run(
            [
                sys.executable,
                "-IBu",
                str(HERE / "wave3.py"),
                "--scope",
                SCOPE,
                "--dry-run",
                "wave5",
                "--step",
                "readiness",
            ],
            env={"PATH": "/usr/bin:/bin"},
            check=True,
        )
    import window

    window.apply(a.window, a.step)


if __name__ == "__main__":
    try:
        main()
    except ValueError as err:
        print("HOLD", str(err))
        sys.exit(2)
