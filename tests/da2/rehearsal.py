"""Count-matched synthetic replay on a socket-only PostgreSQL test cluster."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import sys

from da2.db import laboratory, transaction
from da2.engine import Engine
from da2.snapshot import Material, Snapshot
from da2.score_repo import import_source, documents


def material(doc):
    raw = json.dumps(doc, sort_keys=True).encode()
    return Material(raw, sha256(raw).hexdigest(), 1704000000000000000, 1704000000000000000)


def synthetic_source(index, shape):
    managed, missing, sizes = shape
    snap = Snapshot.__new__(Snapshot)
    snap.sid = f"fixture{index}"
    snap.files, snap.commits, snap.projection = {}, {}, {}
    snap.head = None
    snap.gaps, snap.tombstones = [], []
    history = []
    for i in range(max(x[0] for x in sizes)):
        f = material({"_meta": {"full": i == 0}, "songs": [{"song_no": "001", "level": 4, "high_score": i}]})
        history.append((f"history/data_20261201_000000_{i:06d}.json", f))
    parent = "f" * 32 if missing else None
    previous = set()
    for seq, (length, current) in enumerate(sizes):
        view = dict(history[:length])
        if current:
            view["current"] = material({"songs": [{"song_no": "001", "level": 4, "high_score": length - 1}]})
        if managed:
            cid = f"{index:016x}{seq:016x}"
            doc = dict(
                identity=snap.sid,
                schema=1,
                commitId=cid,
                previousCommitId=parent,
                sequence=seq + missing,
                files={k: dict(sha256=f.digest, bytes=len(f.raw)) for k, f in view.items()},
            )
            if missing and not seq:
                snap.gaps.append(("missing_parent", cid, parent))
            snap.commits[cid] = doc
            snap.head = parent = cid
            snap.files["commits/" + cid + ".json"] = snap.files["head"] = material(doc)
            snap.tombstones.extend((cid, k) for k in previous - view.keys())
            previous = set(view)
            for f in view.values():
                snap.files["objects/" + f.digest] = f
    snap.projection = view
    snap.files.update(view)
    if not current:
        snap.gaps.append(("absent_current", "current", None))
    elif not managed:
        snap.gaps.append(("legacy_current", "current", None))
    return snap


def verify(engine, snap):
    key = "score/" + sha256(snap.sid.encode()).hexdigest()
    with transaction(engine.conn, "score", "loader") as cur:
        tables = dict(engine.export(cur, key, ["chart_score", "field_value", "observation"]))
    docs = documents(tables["chart_score"], tables["field_value"])
    stats = Counter()
    state = {}
    for _, revision, ordinal, _, digest, *_ in sorted(tables["observation"]):
        doc = docs[digest]
        if ordinal:
            if doc["_meta"]["full"]:
                state = {}
            for song in doc["songs"]:
                state[song["song_no"], song["level"]] = song["high_score"]
            if state != {("001", 4): ordinal - 1}:
                raise ValueError("SQL history mismatch")
            stats["history" if revision == (snap.head or "legacy") else "older"] += 1
        else:
            stats["current_entries"] += 1
    return stats


def execute(path):
    shapes = json.loads(path.read_bytes())
    counts = Counter()
    with laboratory() as conn:
        engine = Engine(conn, "score", "synthetic-counts", sha256(path.read_bytes()).hexdigest(), "v1")
        print(engine.run, flush=True)
        for i, shape in enumerate(shapes):
            snap = synthetic_source(i, shape)
            status = import_source(engine, snap)
            if status != ("quarantined" if snap.gaps else "verified"):
                raise RuntimeError((i, status))
            counts.update(verify(engine, snap))
            counts[status] += 1
            if i % 250 == 0:
                print(i, counts, flush=True)
    expected = sum(sum(size[0] for size in shape[2]) for shape in shapes)
    if counts["history"] + counts["older"] != expected:
        raise ValueError("entry count")
    print(dict(counts))


if __name__ == "__main__":
    execute(Path(sys.argv[1]))
