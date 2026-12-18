"""Restore an active Wahlap or derived u0 projection misclassified by a stale backup marker.

The actual score and history must come from the sealed live inventory. A backup
is never an import source. No change to ownership, binding, deletion or rewards.
"""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys

import orjson

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recover_history import database, recover
from history_cursor import continuity
from da2.engine import copy_rows, fingerprint
from da2.runtime_score_import import _checksum
from da2.score import COLUMNS, _decode, restore_document
from da2.verify_current import _current_shape


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def checked(path, entry):
    require(path.is_file() and not path.is_symlink(), "missing original")
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == entry[0], "content drift")
    return raw


def merged_owner(cur, run, sid):
    from taiko_application.merged_bind import build_virtual_user_id

    match = re.fullmatch(r"u0_(qq_official|onebot_v11)_([a-zA-Z0-9_-]{1,128})", sid)
    require(match, "invalid derived source")
    owner = ":".join(match.groups())
    require(build_virtual_user_id(owner) == sid, "virtual owner mismatch")
    cur.execute("""SELECT b.id::text,b.is_current,
                   EXISTS(SELECT FROM score.source s WHERE s.run_id=b.run_id
                       AND s.source_id=b.id::text AND s.current_present)
                   FROM principal.bind b WHERE b.run_id=%s AND b.qq=%s
                   ORDER BY b.id::text FOR SHARE""", (run,owner))
    bindings = cur.fetchall()
    members = [b[0] for b in bindings if b[2]]
    selected = [b[0] for b in bindings if b[1]]
    require(len(selected)==1 and 2 <= len(members)==len(bindings)==len(set(members))
            and all(m.isdecimal() for m in members), "inactive members")
    return members, selected[0]


def check_merged(doc, members, profile):
    meta = doc["_meta"]
    require(meta["source"]=="merged-bind" and meta["merge_topology"]==members
            and meta["full"] is True and str(doc["profile"]["userid"]) in members
            and (profile is None or str(doc["profile"]["userid"])==profile),
            "merged snapshot does not belong to current binding set")


def active_rows(root, sid, entries, merged=None):
    raw = checked(root / (sid+"data.json"), entries["current"])
    digest, mt, ct = entries["current"]
    directory = root / ".taiko-publications" / sid
    require(not (directory.is_symlink() or directory.parent.is_symlink()
                 or (root/sid).is_symlink()), "invalid source directory")
    head = orjson.loads(checked(directory/"committed.json", entries["head"]))
    version = continuity(directory,entries,sid,head["commitId"],digest)
    require(version and head["identity"] == sid and head["sequence"] == version[0]
            and head["files"]["current"]["sha256"] == digest, "active version mismatch")
    archives = list((root / ".manual_deleted").glob(sid+"-*/backup.json"))
    require(archives, "no prior backup marker")
    for archive in archives:
        require(not any(p.is_symlink() for p in (archive,archive.parent,archive.parent.parent)),
                "invalid archive marker")
        marker = orjson.loads(archive.read_bytes())
        require(marker["identity"] == sid and marker["source"]["identity"] == sid
                and marker["source"]["sequence"] < version[0]
                and marker["source"]["commitId"] != version[1]
                and archive.stat().st_mtime_ns < mt, "backup not superseded")
    rows = {table: [] for table in COLUMNS}
    gaps = set()
    state, writer, account, observed = _decode(raw,(sid,digest),rows,gaps)
    expected = ("full","merged-bind",None) if merged else ("full","wahlap",sid)
    require(not gaps and (state,writer,account)==expected,"unverified writer")
    doc = restore_document(rows["chart_score"],rows["field_value"])
    require(doc == orjson.loads(raw) and _current_shape(doc)
            and (merged or str(doc["profile"]["userid"]) == sid), "current projection mismatch")
    if merged:
        check_merged(doc,*merged)
        for name,entry in entries.items():
            if name.startswith("history/data_") and name.endswith(".json"):
                require(head["files"][name]["sha256"]==entry[0], "unpublished snapshot")
                snapshot = orjson.loads(checked(root/sid/Path(name).name,entry))
                check_merged(snapshot,merged[0],None)
    rows["source"] = [(sid,"current_only",True)]
    rows["material"] = [(sid,"current",digest,mt,ct)]
    rows["raw_record"] = [(sid,digest,len(raw),raw)]
    rows["observation"] = [(sid,version[1],0,"current",digest,mt,ct,state,writer,account,"current",observed)]
    return rows, version


def restore(cur, root, run, sid):
    derived = sid.startswith("u0_")
    require(derived or re.fullmatch(r"[0-9]{1,25}",sid), "invalid source")
    key = "score/" + sha256(sid.encode()).hexdigest()
    scope = (run,key,sid)
    cur.execute("SET LOCAL lock_timeout='4s'")
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f"score/{run}/{sid}",))
    cur.execute("""SELECT EXISTS(SELECT FROM score.migration_run WHERE run_id=%s AND source_system='runtime'),
        EXISTS(SELECT FROM score.partition WHERE run_id=%s AND partition_key=%s),
        EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=%s AND taiko_id=%s),
        EXISTS(SELECT FROM identity.web_taiko_binding_revocations WHERE run_id=%s AND taiko_id=%s),
        EXISTS(SELECT FROM identity.web_taiko_bindings WHERE run_id=%s AND taiko_id=%s
               AND source='wahlap' AND is_current=1),
        EXISTS(SELECT FROM principal.bind WHERE run_id=%s AND id=%s AND source='wahlap' AND is_current=1)
        """,(run,run,key,run,sid,run,sid,run,sid,run,sid))
    flags = cur.fetchone()
    require(flags==(True,False,False,False,not derived,not derived),"inactive, revoked or already projected")
    merged = merged_owner(cur,run,sid) if derived else None
    cur.execute("""SELECT p.run_id,p.actual_hash,r.original_bytes,r.digest FROM score.raw_record r
        JOIN score.partition p USING(run_id,partition_key) JOIN score.migration_run m USING(run_id)
        WHERE m.source_system='publication-manifest' AND p.partition_key=%s AND r.source_id=%s
        AND p.expected_hash=p.actual_hash AND p.expected_count=p.imported_count
        AND p.status='quarantined'""",(key,sid))
    evidence = cur.fetchall()
    require(len(evidence)==1,"ambiguous original")
    stage,original,raw,ref=evidence[0]
    require(sha256(raw).hexdigest()==ref,"manifest drift")
    _,owner,entries,kind=orjson.loads(bytes(raw))
    require(kind=="withheld" and owner==sid and "current" in entries, "missing active inventory")
    cur.execute("SELECT issue FROM score.source_gap WHERE run_id=%s AND partition_key=%s",(stage,key))
    require({row[0] for row in cur} <= {"wave3_withheld","missing_parent","unknown_history_kind","orphan_object"},
            "unresolved gaps")
    rows, version = active_rows(root,sid,entries,merged)
    cur.execute("""SELECT snapshot,sequence FROM portfolio.live_batches
                    WHERE run_id=%s AND scope_key=%s ORDER BY rowid DESC LIMIT 1""",(run,sid))
    cursor = cur.fetchone()
    require((derived and cursor is None) or cursor==(version[1],version[0]), "recommendation belongs to another version")
    cur.execute("""SELECT version::jsonb->0->>'id',(version::jsonb->0->>'sequence')::bigint
                    FROM growth.practice_sync_cursor WHERE run_id=%s AND player=%s""",(run,sid))
    cursor = cur.fetchone()
    require((derived and cursor is None) or cursor==(version[1],version[0]), "practice belongs to another version")
    expected = fingerprint(rows)
    cur.execute("""INSERT INTO score.partition(run_id,partition_key,expected_count,expected_hash,status)
               VALUES(%s,%s,%s,%s,'loading')""",(run,key,*expected))
    for table,data in rows.items():
        if data:
            copy_rows(cur,"score."+table,(run,key),data)
    require(_checksum(cur,run,key)==expected,"PG checksum mismatch")
    cur.execute("""UPDATE score.partition SET imported_count=%s,actual_hash=%s,status='verified',
                difference_count=0,updated_at=now() WHERE run_id=%s AND partition_key=%s""",(*expected,run,key))
    cur.execute("""INSERT INTO score.promotion(run_id,partition_key,source_run,original_hash)
                VALUES(%s,%s,%s,%s)""",(run,key,stage,original))
    digest=entries["current"][0]
    cur.execute("""INSERT INTO score.current_seal(run_id,partition_key,source_id,revision,digest,origin)
                VALUES(%s,%s,%s,%s,%s,'managed_current_only')""",(*scope,version[1],digest))
    stats=recover(cur,scope,root/sid,entries,digest,True)
    require(stats["same"] and stats["files"] and not stats["alias"],"history mismatch")
    cur.execute("""UPDATE score.history_recovery SET prior_sequence=%s,prior_version=%s,prior_parent=%s
                WHERE run_id=%s AND partition_key=%s AND source_id=%s""",(*version,*scope))
    return dict(sequence=version[0],**stats)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--source",required=True)
    parser.add_argument("--run",required=True)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    conn=database()
    with conn,conn.cursor() as cur:
        result=restore(cur,Path("/home/sigaer/taiko/userdata"),args.run,args.source)
        if not args.apply:
            conn.rollback()
    print("committed" if args.apply else "rolled back",result)
