"""One-time, resumable recovery of sealed scores. Never imported by services."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta
import hashlib
import hmac
import os
from pathlib import Path
import pwd
import re
import sys
from zoneinfo import ZoneInfo

import orjson
import psycopg2
from psycopg2.extras import execute_values

sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parent)]
from taiko_bot.history_adapter import snapshot_name_time
from taiko_store.score_baseline import _observation_time

TZ = ZoneInfo("Asia/Shanghai")
COHORT = """SELECT c.partition_key,c.source_id,c.origin,c.digest,
 n.admitted_at IS NULL OR n.admitted_at > %s,
 convert_from(r.original_bytes,'UTF8')::jsonb->2,
 ARRAY(SELECT DISTINCT issue FROM score.source_gap g WHERE g.run_id=p.source_run
          AND g.source_id=c.source_id ORDER BY issue)
 FROM score.current_seal c JOIN score.promotion p USING(run_id,partition_key)
 JOIN score.raw_record r ON r.run_id=p.source_run AND r.partition_key=p.partition_key
 LEFT JOIN score.native_origin n ON n.run_id=c.run_id AND n.partition_key=c.partition_key
 WHERE c.run_id=%s ORDER BY c.partition_key"""


def database():
    uid = os.geteuid()
    try:
        os.seteuid(pwd.getpwnam("taiko-pg").pw_uid)
        return psycopg2.connect(host="/run/taiko-da2-pg", port=55432, dbname="taiko_da2",
                                user="taiko_db_admin", application_name="history-recovery")
    finally:
        os.seteuid(uid)


def classify(doc):
    meta = doc.get("_meta") or {}
    full = (isinstance(doc.get("songs"), list) and isinstance(doc.get("profile"), dict)
            and isinstance(doc.get("achievement"), dict))
    if full and not meta:
        return "implicit"
    if full and meta.get("full") is True:
        return "full"
    if meta.get("full") is False:
        return "delta"
    # The original trend reader overlays nonempty unversioned metadata on the last base.
    if full and set(meta) == {"source", "synced_at"} and meta["source"] == "wahlap":
        return "legacy_patch"
    raise ValueError("unrecognized snapshot")


def replay(state, doc, kind, stats):
    if kind in ("implicit", "full"):
        state.clear()
    for song in doc.get("songs") or ():
        key = song["song_no"], song["level"]
        if None in key:
            raise ValueError("missing chart")
        if key in state:
            stats["repeat" if state[key] == song else "overwrite"] += 1
        state[key] = song
        stats["songs"] += 1
    for song, level in doc.get("songs_removed") or ():
        stats["removed"] += 1
        state.pop((song, level), None)


def records(directory, entries, sid, uid, stats):
    snapshots = []
    for name, (digest, mt, ct) in entries.items():
        if not name.startswith("history/data_") or not name.endswith(".json"):
            continue
        if not re.fullmatch(r"history/data_[^/\\\x00]+\.json", name):
            raise ValueError("invalid filename")
        stamp = snapshot_name_time(name)
        when = stamp or datetime.fromtimestamp(mt/1e9, TZ).replace(tzinfo=None)
        snapshots.append((when, name, "filename" if stamp else "mtime", mt, ct, digest))
    state, rows = {}, []
    ceiling = datetime.now(TZ).replace(tzinfo=None) + timedelta(minutes=5)
    for i, (when, name, basis, mt, ct, digest) in enumerate(sorted(snapshots), 1):
        path = directory / Path(name).name
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid snapshot path")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("source changed")
        doc = orjson.loads(raw)
        kind = classify(doc)
        if not rows and kind not in ("implicit", "full"):
            raise ValueError("missing base")
        meta = doc.get("_meta") or {}
        account = meta.get("source_account", meta.get("sourceAccount"))
        profile = (doc.get("profile") or {}).get("userid")
        if account is not None and str(account) != sid:
            raise ValueError("source mismatch")
        if profile is not None and str(profile) != sid and meta.get("source") != "merged-bind":
            if str(profile) != str(uid):
                raise ValueError("profile differs from sealed score")
            stats["alias"] += 1
        observed, origin = _observation_time(meta, mt/1e9)
        if when > ceiling or (origin != "file-mtime" and observed > ceiling):
            stats["future"] += 1
        else:
            replay(state, doc, kind, stats)
        stats[kind] += 1
        rows.append((i, name, when, basis, mt, ct, None if origin=="file-mtime" else observed,
                     meta.get("source"), kind, digest, len(raw), raw.decode()))
    return state, rows


def recover(cursor, scope, directory, entries, digest, apply):
    cursor.execute("""SELECT original_bytes FROM score.raw_record WHERE
        (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s)""", (*scope, digest))
    raw = bytes(cursor.fetchone()[0])
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("invalid seal")
    current = orjson.loads(raw)
    stats = Counter()
    uid = (current.get("profile") or {}).get("userid")
    state, rows = records(directory, entries, scope[2], uid, stats)
    if rows:
        current_map = {}
        replay(current_map, current, "full", Counter())
        stats["charts"] = len(state)
        stats["current"] = len(current_map)
        stats["history_only"] = len(state.keys()-current_map.keys())
        stats["current_only"] = len(current_map.keys()-state.keys())
        stats["different"] = sum(state[k] != current_map[k] for k in state.keys() & current_map.keys())
        stats["same"] = int(state == current_map)
    stats["files"] = len(rows)
    version = hashlib.sha256(orjson.dumps([digest, [(r[1],r[9]) for r in rows]])).hexdigest()
    cursor.execute("""SELECT version FROM score.history_recovery WHERE
        (run_id,partition_key,source_id)=(%s,%s,%s)""", scope)
    existing = cursor.fetchone()
    if existing and existing != (version,):
        raise ValueError("conflicting recovery")
    if not existing and apply and rows:
        execute_values(cursor, "INSERT INTO score.history_snapshot VALUES %s",
                       [(*scope, *r) for r in rows], page_size=24)
    if existing or apply:
        cursor.execute("""SELECT ordinal,logical_name,encode(sha256(convert_to(payload::text,'UTF8')),'hex'),
        kind,mtime_ns,ctime_ns FROM score.history_snapshot WHERE (run_id,partition_key,source_id)=(%s,%s,%s)
        ORDER BY ordinal""", scope)
        if cursor.fetchall() != [(r[0],r[1],r[9],r[8],r[4],r[5]) for r in rows]:
            raise ValueError("history readback mismatch")
        if not existing:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                           (f"score/{scope[0]}/{scope[2]}",))
            cursor.execute("""INSERT INTO score.history_recovery
                (run_id,partition_key,source_id,baseline_digest,files,gaps,version,matches_current)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (*scope,digest,len(rows),int(not rows)+stats["future"],version,bool(stats["same"])))
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    secret = args.key.read_bytes()
    if len(secret) < 32:
        raise ValueError("missing private report key")
    conn = database()
    with conn, conn.cursor() as cur:
        cur.execute(COHORT, (args.as_of, args.run))
        sources = cur.fetchall()
    totals = Counter()
    columns = "files future full implicit delta legacy_patch songs removed repeat overwrite alias charts current history_only current_only different same".split()
    output = csv.writer(sys.stdout)
    output.writerow(["ref","cohort","origin","issues","addressable","status",*columns])
    for index, (key,sid,origin,digest,in_scope,entries,gaps) in enumerate(sources,1):
        ref = hmac.new(secret,sid.encode(),"sha256").hexdigest()[:24]
        directory = args.root / sid
        try:
            if not sid or sid in (".","..") or "/" in sid or directory.is_symlink():
                raise ValueError("invalid source path")
            with conn, conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='3s'")
                stats = recover(cur,(args.run,key,sid),directory,entries,digest,args.apply)
            status = "verified" if args.apply else "preview"
            if in_scope:
                totals.update(stats)
        except Exception as exc:
            print(ref,type(exc).__name__,exc.__traceback__.tb_next.tb_lineno if exc.__traceback__.tb_next else 0,
                  getattr(exc,"pgcode",""),file=sys.stderr)
            stats, status = Counter(), "error"
            totals["errors"] += 1
        output.writerow([ref,int(in_scope),origin,"+".join(gaps),int(bool(re.fullmatch(
            r"[A-Za-z0-9_-]{1,128}",sid))),status,*[stats[k] for k in columns]])
        if index % 100 == 0:
            print(index, totals["files"], totals["errors"], file=sys.stderr)
    if args.apply:
        from history_cursor import restore
        print("optional prior cursors", restore(conn,args.root,args.run),file=sys.stderr)
    print(totals,file=sys.stderr)
    return int(bool(totals["errors"]))


if __name__ == "__main__":
    sys.exit(main())
