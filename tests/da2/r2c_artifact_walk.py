"""Run staged Bot journeys in a clean, offline interpreter with no development tree.

Use an unprivileged UID, -IB and only the exported test files listed in
reports/makina/r2-round3-packaging.md. Nothing is copied into the Bot.
"""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

CHECK = Path(__file__).with_name("r2c_artifact.py")
MODULES = ("owner_journeys", "commands", "delivery", "redelivery", "transport_audit", "lease_boundary",
           "action_snapshot", "mobile", "final_privacy", "scene_png", "slots", "calendar")
PRODUCTS = {"taiko_bot", "taiko_store", "taiko_runtime", "taiko_application", "sakura_command_routing", "da2"}


def _scratch_only(path):
    def guard(event, args):
        if event == "sqlite3.connect":
            name = os.fsdecode(args[0])
            if name.startswith("file:"):
                uri = urlsplit(name)
                assert not uri.netloc
                name = unquote(uri.path)
            assert name and Path(name).resolve().is_relative_to(path), name
        elif event in ("socket.getaddrinfo", "os.system"):
            raise RuntimeError(event)
        elif event == "open" and isinstance(args[0], (str, bytes)):
            flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
            if args[2] & flags:
                assert Path(os.fsdecode(args[0])).resolve().is_relative_to(path), args[0]
    return guard


def exercise(bot, runtime, fixtures):
    if "TAIKO_DA2_RUN_ID" in os.environ or not sys.flags.isolated or not __debug__:
        raise SystemExit("Use a clean environment, -IB and unprivileged temporary storage")
    assert {p.name for p in fixtures.iterdir()} == {"tests", "docs", "scripts"}
    assert not any(p.is_symlink() for p in fixtures.rglob("*"))
    # Installs the network and subprocess guard, checks the entire RECORD
    # and imports the real command handler before the QA path is added.
    runpy.run_path(str(CHECK))["verify"](bot, runtime)
    sys.path.append(str(fixtures / "tests/makina"))
    with tempfile.TemporaryDirectory() as scratch:
        os.environ.update(QA_RUN_TMPDIR=scratch, QA_EVIDENCE_DIR=scratch)
        sys.addaudithook(_scratch_only(Path(scratch).resolve()))
        suite = unittest.TestSuite()
        modules = ["test_r2c_" + name for name in MODULES]
        modules.append("test_r2b_chapters")
        release_cases = {p.stem for p in (fixtures / "tests/makina").glob("test_release_*.py")}
        assert {"test_release_calendar", "test_release_stuck", "test_release_max", "test_release_year"} <= release_cases
        modules.extend(sorted(release_cases))
        for name in modules:
            checks = unittest.defaultTestLoader.loadTestsFromName(name)
            assert checks.countTestCases() > 0, name
            suite.addTests(checks)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped:
            raise SystemExit(1)
        origins = [Path(mod.__file__).resolve() for name, mod in sys.modules.items()
                   if name.split(".")[0] in PRODUCTS and getattr(mod, "__file__", None)]
        assert origins and all(p.is_relative_to(bot) for p in origins)
        print("Verified product module locations", len(origins), flush=True)


if __name__ == "__main__":
    exercise(*(Path(s).resolve(strict=True) for s in sys.argv[1:]))
