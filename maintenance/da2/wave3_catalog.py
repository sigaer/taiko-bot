"""Bind the frozen catalog, calculator, switches and local dispatch policy."""

from pathlib import Path
import os

from da2 import catalog, control, control_import, models
from da2.engine import Engine
from da2.runtime import activate
from wave3 import ROOT, RUN, require

SWITCH = Path("/root/da2-window-20261214/control/sealed.sqlite3")
CONTROL = "8fc8493e15a0d0ffd4ca374db2cf8a775ba4424e7ab856560e055d37c5b9c6bc"


def run(conn, apply):
    from collect import ROOTS
    from taiko_bot.services.sync_dispatch_targets import get_sync_targets
    from taiko_bot.offline.fingerprint import artifact_identity

    # Capture the packaged local target without invoking a runtime DB session.
    del os.environ["TAIKO_DA2_RUN_ID"]
    try:
        targets = get_sync_targets()
    finally:
        os.environ["TAIKO_DA2_RUN_ID"] = RUN
    require([t.kind for t in targets] == ["local"])
    import shlex, subprocess

    unit = shlex.split(
        subprocess.check_output(
            ["systemctl", "show", "taiko-bot.service", "-p", "Environment", "--value"], text=True
        )
    )
    policy = [
        s
        for s in unit + Path("/etc/taiko-runtime.env").read_text().splitlines()
        if s.startswith(
            (
                "TAIKO_RECOMMENDATION_POLICY=",
                "TAIKO_RECOMMENDATION_DEBOUNCE_SECONDS=",
                "TAIKO_RECOMMENDATION_MAX_WAIT_SECONDS=",
            )
        )
    ]
    require(policy == ["TAIKO_RECOMMENDATION_POLICY=r3-v1"])
    files = {}
    for name in catalog.FILES + catalog.OPTIONAL:
        path = ROOTS["Catalog"] / name
        require(path.resolve(strict=True) == path)
        files[name] = path.read_bytes()
    calculator = ROOT.parent / "taiko-forum/taiko_viewer/.tja-runtime"
    require(
        (calculator / "calculate.py").read_bytes()
        == (calculator.parent / "scripts/tja/calculate.py").read_bytes()
    )
    lines = list(control_import._snapshot(SWITCH, control_import._SWITCH))
    lines.append(control_import._line("whitelist", 0, b"{}"))
    require(control_import.fingerprint({"switch_input": lines})[1] == CONTROL)
    print("datasets", len(files), "artifact", artifact_identity())
    if not apply:
        return
    print("catalog", catalog.seed(conn, RUN, files))
    print("growth", models.register_growth(conn, RUN, files))
    print("rating", models.register_rating(conn, RUN, calculator))
    activate(conn, "compute", RUN)
    control.seed(conn, RUN, "closed-" + CONTROL, "r3-v1", 10, 30, targets)
    stage = Engine(conn, "control", "command-snapshot", CONTROL, "closed-1")
    require(control_import.import_snapshot(stage, SWITCH, b"{}") == "verified")
    print("control", control_import.promote(conn, stage.run))
