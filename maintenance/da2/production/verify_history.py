"""Read back every addressable source using the installed Bot role. No messages."""
import sys
from collections import Counter
from pathlib import Path
import time

sys.path[:0] = ["/opt/taiko-da2/final-1214/" + part for part in ("bot", "lib", "ops")]
from da2 import runtime
from taiko_store.publication import PublicationStore
from taiko_bot.runtime.player.center.b30_history import _history_snapshot_inputs, _reconstruct_user_snapshots
from taiko_bot.runtime.player.center.score_calculator import compute_all_from_userdata_records


def chart_map(doc):
    return {(row["song_no"],row["level"]): row for row in doc["songs"]}


def check(sid, expected):
    store = PublicationStore("/tmp/da2/userdata", sid, read_only=True)
    with store.shared():
        view = store.reader()
        assert len(view.recovered) == expected
        names = view.history_names()
        current = view.decoded()
        if not expected:
            return "current-only", len(names), 0, 0
        inputs = list(_history_snapshot_inputs(view))
        rebuilt = _reconstruct_user_snapshots(inputs, max_days=1)
        assert rebuilt and len(inputs) == len(names)
        history = chart_map(rebuilt[-1][1])
        live = chart_map(current)
        assert history == live, "unexpected chart drift"
        points = 0
        if history and sid.isdecimal():
            points = len(compute_all_from_userdata_records(list(history.values())))
        return "live" if not view.current_only else "sealed", len(names), len(history), points


def main():
    with runtime.session("score",readonly=True) as cursor:
        cursor.execute("""SELECT source_id,files-CASE WHEN files>0 THEN gaps ELSE 0 END
            FROM score.history_recovery WHERE run_id=%s ORDER BY partition_key""", (runtime.run_id(),))
        sources = cursor.fetchall()
    totals = Counter()
    start = time.monotonic()
    for i,(sid,expected) in enumerate(sources,1):
        if len(sys.argv) > 1 and not int(sys.argv[1]) <= i <= int(sys.argv[2]):
            continue
        try:
            kind,seen,charts,rated = check(sid,expected)
            totals[kind] += 1
            totals["snapshots"] += seen
            totals["charts"] += charts
            totals["rated"] += int(rated > 0)
            print(i,kind,seen,charts,rated)
        except Exception as exc:
            import traceback
            print(i,"ERROR",type(exc).__name__,[(Path(x.filename).name,x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)[-4:]])
            totals["errors"] += 1
            if totals["errors"] >= 5:
                break
        if i%100==0:
            print("batch",i,round(time.monotonic()-start,1),dict(totals))
    print("total",dict(totals))
    return int(bool(totals["errors"]))


if __name__=="__main__":
    sys.exit(main())
