"""Exercise the application reader without mounting the score directory."""

from collections import Counter
from pathlib import Path
import os
import orjson

from taiko_store import PublicationStore
from .db import SQL, install, laboratory, transaction
from .runtime import run_id, activate
from .runtime_score_import import promote


def check(source_run, *, activate_verified=False):
    run = run_id()
    if not run or run == source_run:
        raise ValueError("separate business run required")
    hidden = Path(os.environ["DA2_TEST_SOCKET"]) / "not-mounted"
    if hidden.exists() or hidden.is_symlink():
        raise ValueError("expected absent legacy path")
    counts = Counter()
    with laboratory() as conn:
        if activate_verified:
            install(conn, "score", SQL / "score.sql")
            activate(conn, "score", run)
        with transaction(conn, "score", "loader") as cur:
            cur.execute(
                """SELECT partition_key,source_id FROM score.source JOIN score.partition USING(run_id,partition_key)
             WHERE run_id=%s AND status='verified' AND kind='managed' ORDER BY imported_count DESC""",
                (source_run,),
            )
            rows = cur.fetchall()
        if not rows:
            raise ValueError("empty verified cohort")
        for i, (key, sid) in enumerate(rows, 1):
            if activate_verified:
                fresh = promote(conn, source_run, run, key)
                counts["promoted" if fresh else "resumed"] += 1
            with transaction(conn, "score", "loader") as cur:
                cur.execute(
                    """SELECT logical_name,digest FROM score.observation JOIN score.head USING(run_id,partition_key,source_id) WHERE run_id=%s AND partition_key=%s AND revision=commit_id""",
                    (source_run, key),
                )
                expected = dict(cur)
            with PublicationStore(hidden, sid).shared() as store:
                view = store.reader()
                if {k: v["sha256"] for k, v in view.manifest["files"].items()} != expected:
                    raise ValueError("manifest mismatch")
                if view.document() != orjson.loads(view.current_raw()):
                    raise ValueError("current mismatch")
                counts["current"] += 1
                for name in view.history_names():
                    if view.document("history/" + name) != orjson.loads(view.history_raw(name)):
                        raise ValueError("history mismatch")
                    counts["history"] += 1
            if i % 50 == 0 or i == 1:
                print(i, dict(counts), flush=True)
    if hidden.exists():
        raise ValueError("unexpected score directory created")
    return dict(counts)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_run")
    parser.add_argument("--activate-verified", action="store_true")
    args = parser.parse_args()
    print("checked", check(args.source_run, activate_verified=args.activate_verified))
