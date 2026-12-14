"""Stage sealed per-source manifests. Materialize business rows exactly once."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import re

import orjson
from da2.ops.final_score import ROOT, scan, fingerprint
from da2.snapshot import Snapshot, sources, deleted
from da2.score import COLUMNS, score_rows, restore_document
from da2.verify_current import HISTORY, DOCUMENT, _current_shape
from da2.engine import Engine
from da2.db import transaction
from da2.runtime import activate
from wave3 import RUN, require

CLOSED = "070f5a7d6c3556b83565061ead853b658a27c1715f372ebc801fba8539e82836"


def inventory():
    seal = sha256()
    blocked = set()
    with ThreadPoolExecutor(max_workers=5) as pool:
        states = dict(pool.map(scan, sources(ROOT)))
    for sid, state in states.items():
        for name, (checksum, mt, ct) in sorted(state.items()):
            seal.update(repr((sid, name, checksum, mt, ct)).encode() + b"\0")
    for key, files in deleted(ROOT):
        seal.update(repr((key, sorted(fingerprint(files).items()))).encode())
        match = re.fullmatch(r"([\w-]+)-([a-f0-9]{32})", key)
        roots = {n[:-9] for n in files if "/" not in n and n.endswith("data.json") and len(n) > 9}
        require(match or roots)
        blocked.update(roots)
        if match:
            blocked.add(match[1])
    print(
        "closed",
        len(states),
        seal.hexdigest(),
        "deletion matches",
        len(blocked.intersection(states)),
        flush=True,
    )
    require(seal.hexdigest() == CLOSED and len(states) == 2068)
    return states, blocked


def project(snap, rows, blocked):
    sid = snap.sid
    f = snap.files.get("current")
    if sid in blocked or not f:
        return "withheld", None
    rev = snap.head or "legacy"
    if not snap.head and snap.commits:
        return "ambiguous", None
    for _, issue, ref, _ in rows["source_gap"]:
        if issue in HISTORY or (issue == "legacy_current" and not snap.head):
            continue
        if issue in DOCUMENT and ref.split("/")[0] != f.digest:
            continue
        return "unresolved", None
    current = {name: [] for name in COLUMNS}
    current["source"] = [(sid, "current_only", True)]
    current["material"] = [r for r in rows["material"] if r[1] == "current"]
    current["observation"] = [r for r in rows["observation"] if r[1:5] == (rev, 0, "current", f.digest)]
    for name in ("raw_record", "chart_score", "field_value", "merge_input"):
        current[name] = [r for r in rows[name] if r[1] == f.digest]
    require(all(len(current[t]) == 1 for t in ("material", "observation", "raw_record")))
    doc = restore_document(current["chart_score"], current["field_value"])
    require(
        orjson.dumps(doc, option=orjson.OPT_SORT_KEYS)
        == orjson.dumps(orjson.loads(f.raw), option=orjson.OPT_SORT_KEYS)
    )
    if not _current_shape(doc):
        return "invalid", None
    if snap.head and not rows["source_gap"]:
        return "managed", rows
    return ("managed_current_only" if snap.head else "headless"), current


def promote(stage, target, sid, state, blocked):
    snap = Snapshot(ROOT, sid)
    require(fingerprint(snap.files) == state)
    key = "score/" + sha256(sid.encode()).hexdigest()
    rows = score_rows(snap)
    kind, payload = project(snap, rows, blocked)
    evidence = orjson.dumps([CLOSED, sid, state, kind], option=orjson.OPT_SORT_KEYS)
    digest = sha256(evidence).hexdigest()
    gaps = rows["source_gap"][:]
    if not payload:
        gaps.append((sid, "wave3_" + kind, digest, None))
    proof = dict(
        source=[(sid, "manifest", False)],
        raw_record=[(sid, digest, len(evidence), evidence)],
        source_gap=gaps,
    )
    require(stage.load(key, proof, [(g[1], g[2]) for g in gaps]) == ("quarantined" if gaps else "verified"))
    if not payload:
        return kind
    require(target.load(key, payload) == "verified")
    with transaction(target.conn, "score", "loader") as cur:
        cur.execute(
            """INSERT INTO score.promotion(run_id,partition_key,source_run,original_hash)
           SELECT %s,partition_key,run_id,actual_hash FROM score.partition WHERE run_id=%s AND partition_key=%s
           AND actual_hash=expected_hash AND imported_count=expected_count ON CONFLICT DO NOTHING""",
            (RUN, stage.run, key),
        )
        cur.execute(
            """SELECT source_run=p.run_id AND original_hash=p.actual_hash FROM score.promotion r
              JOIN score.partition p ON (r.source_run,r.partition_key)=(p.run_id,p.partition_key)
              WHERE r.run_id=%s AND r.partition_key=%s AND p.run_id=%s""",
            (RUN, key, stage.run),
        )
        require(cur.fetchone() == (True,))
        if kind != "managed":
            values = (RUN, key, sid, snap.head or "legacy", snap.files["current"].digest, kind)
            cur.execute(
                """INSERT INTO score.current_seal(run_id,partition_key,source_id,revision,digest,origin)
                         VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                values,
            )
            cur.execute(
                """SELECT source_id,revision,digest,origin FROM score.current_seal
                        WHERE run_id=%s AND partition_key=%s""",
                values[:2],
            )
            require(cur.fetchone() == values[2:])
    return kind


def chunk(items):
    from contextlib import closing
    from wave3 import admin

    with closing(admin()) as conn:
        stage = Engine(conn, "score", "publication-manifest", CLOSED, "closed-1")
        target = Engine(conn, "score", "runtime", RUN, "business-1")
        require(stage.run != RUN == target.run)
        return Counter(promote(stage, target, sid, state, blocked) for sid, state, blocked in items)


def run(conn, apply):
    states, blocked = inventory()
    if not apply:
        return
    activate(conn, "score", RUN)
    import multiprocessing

    items = [(sid, state, blocked) for sid, state in states.items()]
    counts = Counter()
    with multiprocessing.get_context("fork").Pool(3) as pool:
        for i, result in enumerate(
            pool.imap_unordered(chunk, (items[n : n + 16] for n in range(0, len(items), 16))), 1
        ):
            counts.update(result)
            if i % 4 == 0 or i == 1 or counts.total() == len(items):
                print(counts.total(), dict(counts), flush=True)
    require(counts.total() == len(items))
