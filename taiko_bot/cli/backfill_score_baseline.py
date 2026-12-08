"""Explicit, bounded backfill of existing current scores; no score acquisition."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from taiko_bot.runtime.paths import root
from taiko_store.publication import PublicationStore
from taiko_store.score_baseline import ensure_legacy_history_baseline, has_full_history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--taiko-id", required=True, action="append")
    parser.add_argument("--userdata-dir", type=Path, default=root() / "userdata")
    parser.add_argument("--apply", action="store_true", help="Persist missing baselines; default is read-only")
    args = parser.parse_args()
    if len(args.taiko_id) > 128:
        parser.error("At most 128 explicit accounts per invocation")
    result = []
    for identity in dict.fromkeys(args.taiko_id):
        store = PublicationStore(args.userdata_dir, identity)
        if args.apply:
            with store.exclusive():
                history = ensure_legacy_history_baseline(store)
                complete = has_full_history(store.reader())
            result.append({"id": identity, "history": history, "hasFullBaseline": complete})
        else:
            with store.shared():
                reader = store.reader()
                complete = has_full_history(reader)
                try:
                    reader.current_raw()
                    current = True
                except FileNotFoundError:
                    current = False
            result.append({"id": identity, "hasFullBaseline": complete, "hasCurrent": current})
    print(json.dumps({"applied": args.apply, "accounts": result}))


if __name__ == "__main__":
    main()
