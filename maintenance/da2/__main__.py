"""Run as /usr/bin/python3 -IB maintenance/da2 --scope taiko-full --dry-run plan."""
import argparse
import json
import subprocess
import sys

import host
import fences
from policy import SCOPE, GATES, START, STOP, package_id
from window import apply


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", required=True, choices=[SCOPE])
    parser.add_argument("action", choices=["inspect", "plan", "preview-edge", "seal", "viewer-cut", *GATES])
    parser.add_argument("--window", default="")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.action == "viewer-cut":
        import viewer_cut
        viewer_cut.transfer(args.apply)
    elif args.action == "seal":
        import collect
        collect.capture(args.apply)
    elif args.apply:
        if args.action not in GATES or not args.window:
            parser.error("specific authorized step and window required")
        print(json.dumps(apply(args.window, args.action)))
    elif args.action == "preview-edge":
        import live_edge
        live_edge.overlay(False, False)
    elif args.action == "inspect":
        units = host.status()
        hits = host.candidates()
        print(json.dumps(dict(package=package_id(), units=host.scope_id(units),
                              state={u: [r["ActiveState"], r.get("MainPID")] for u, r in units.items()},
                              candidates=hits, cwd_review=host.cwd_fingerprints(hits), extras=host.extras(),
                              cron=host.CRON.exists(), edge_open=fences.OPEN.exists(), listeners=host.listeners(),
                              database="not checked", frozen="not certified"), indent=2))
    else:
        for k in GATES if args.action == "plan" else [args.action]:
            fence = {"close-edge": "close edge", "hold": "close edge and hold cron",
                     "hold-cron": "hold cron", "restore-cron": "restore cron",
                     "traffic": "open edge", "reopen": "open edge"}.get(k)
            print(json.dumps(dict(dry_run=True, fence=fence, scope=SCOPE, step=k, checks=GATES[k].split(),
                                  stop=STOP.get(k, ()), start=START.get(k, ()))))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print("HOLD", type(exc).__name__, str(exc) if type(exc) is ValueError else "", file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        print("HOLD", type(exc).__name__, file=sys.stderr)
        sys.exit(2)
