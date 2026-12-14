"""Reconcile the frozen center against Wave 1, only to that same offline laboratory."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from da2.db import laboratory, transaction
from da2.payload import engine
from da2.snapshot import Snapshot, deleted, inventory, read, sources
from da2.score_repo import import_source, import_deleted

BASE = "1ac3fe7c-0662-4fc5-99df-3db7753a4903"
PATCH = "5ab48447-800a-44cc-a971-739817b192fe"
ROOT = Path("/home/sigaer/taiko/userdata")


def previous(conn):
    old = defaultdict(dict)
    trash = defaultdict(dict)
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("""SELECT source_id FROM score.source WHERE run_id=%s""", (PATCH,))
        patched = {r[0] for r in cur}
        for run in (BASE, PATCH):
            cur.execute("""SELECT source_id FROM score.source WHERE run_id=%s""", (run,))
            for sid, in cur:
                old[sid] = {}
            cur.execute("""SELECT source_id,logical_name,digest,mtime_ns,ctime_ns
                           FROM score.material WHERE run_id=%s""", (run,))
            for sid, name, checksum, mt, ct in cur:
                if run == PATCH or sid not in patched:
                    old[sid][name] = checksum, mt, ct
        cur.execute("""SELECT bundle,logical_name,digest,mtime_ns,ctime_ns
                       FROM score.deleted_file WHERE run_id=%s""", (BASE,))
        for bundle, name, checksum, mt, ct in cur:
            trash[bundle][name] = checksum, mt, ct
    if (len(old), len(patched), len(trash)) != (2068, 1, 42):
        raise ValueError("baseline scope mismatch")
    return old, trash


def fingerprint(files):
    return {name: (f.digest, f.mtime, f.ctime) for name, f in files.items()}


def scan(sid):
    files = inventory(ROOT, sid)
    return sid, fingerprint({k: read(v[0]) for k, v in files.items()})


def reconcile(conn, apply):
    old, trash = previous(conn)
    changed = {}
    totals = Counter()
    newest = latest = 0
    seal = sha256()
    ids = sources(ROOT)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for sid, state in pool.map(scan, ids):
            if state != old.get(sid):
                changed[sid] = state
            for name, (checksum, mt, ct) in sorted(state.items()):
                seal.update(repr((sid, name, checksum, mt, ct)).encode() + b"\0")
                if name == "current":
                    newest = max(newest, mt)
                if name == "head":
                    latest = max(latest, mt)
    deleted_now = {}
    for key, files in deleted(ROOT):
        state = deleted_now[key] = fingerprint(files)
        seal.update(repr((key, sorted(state.items()))).encode())
    if old.keys() - set(ids) or trash.keys() - deleted_now.keys():
        raise ValueError("missing sources or deletion records need review")
    if sources(ROOT) != ids:
        raise ValueError("source drift")
    report = dict(sources=len(ids), unchanged=len(ids)-len(changed), new=len(set(ids)-old.keys()),
                  changed=len(changed), deleted_bundles=len(deleted_now),
                  changed_deleted=sum(v != trash.get(k) for k, v in deleted_now.items()),
                  latest_current=datetime.fromtimestamp(newest / 1e9, ZoneInfo("Asia/Shanghai")).isoformat(),
                  latest_head=datetime.fromtimestamp(latest / 1e9, ZoneInfo("Asia/Shanghai")).isoformat(),
                  sha256=seal.hexdigest())
    if not apply:
        return report
    batch = engine(conn, "closed-" + seal.hexdigest())
    report.update(run=batch.run)
    print(json.dumps(report), flush=True)
    for key, files in deleted(ROOT):
        if fingerprint(files) != deleted_now[key]:
            raise ValueError("deletion drift")
        if deleted_now[key] != trash.get(key):
            totals["deleted_" + import_deleted(batch, key, files)] += 1
    for sid, state in changed.items():
        snap = Snapshot(ROOT, sid)
        if fingerprint(snap.files) != state:
            raise ValueError("watermark drift")
        totals[import_source(batch, snap)] += 1
    with transaction(conn, "score", "loader") as cur:
        cur.execute("""SELECT count(*), count(*) FILTER(WHERE expected_hash IS DISTINCT FROM actual_hash
          OR expected_count<>imported_count OR status NOT IN ('verified','quarantined'))
          FROM score.partition WHERE run_id=%s""", (batch.run,))
        n, mismatch = cur.fetchone()
        if mismatch or n != len(changed) + report["changed_deleted"]:
            raise ValueError("score evidence mismatch")
        cur.execute("SELECT issue,count(*) FROM score.difference WHERE run_id=%s GROUP BY issue", (batch.run,))
        report["issues"] = dict(cur.fetchall())
    report.update(partitions=totals, readback_mismatch=mismatch)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if (os.getenv("DA2_TEST_SOCKET") != "/var/tmp/da2-score-1214" or
            os.getenv("DA2_TEST_DB") != "da2_offline_test" or ROOT.resolve() != ROOT or
            not os.statvfs(ROOT).f_flag & os.ST_RDONLY):
        raise SystemExit("frozen source and Wave 1 laboratory required")
    with laboratory() as db:
        print(json.dumps(reconcile(db, args.apply)))
