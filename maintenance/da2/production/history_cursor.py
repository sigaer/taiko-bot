"""Optional continuity for existing recommendation/practice cursors, never a history gate."""
import hashlib
import re
import orjson


def continuity(directory, entries, sid, revision, digest):
    name = f"commits/{revision}.json"
    if name not in entries or not re.fullmatch("[a-f0-9]{32}", revision):
        return None
    try:
        if any(p.is_symlink() for p in (directory.parent, directory, directory/"commits", directory/name)):
            return None
        raw = (directory/name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entries[name][0]:
            return None
        doc = orjson.loads(raw)
        if (doc["identity"] != sid or doc["commitId"] != revision or
                doc["files"]["current"]["sha256"] != digest or
                type(doc["sequence"]) is not int or not 0 <= doc["sequence"] < 2**62):
            return None
        parent = doc.get("previousCommitId")
        return doc["sequence"], revision, parent if re.fullmatch("[a-f0-9]{32}", str(parent)) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restore(conn, root, run):
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT c.partition_key,c.source_id,c.revision,c.digest,
             convert_from(r.original_bytes,'UTF8')::jsonb->2 FROM score.current_seal c
             JOIN score.promotion p USING(run_id,partition_key) JOIN score.raw_record r
              ON r.run_id=p.source_run AND r.partition_key=p.partition_key
             WHERE c.run_id=%s AND c.origin='managed_current_only'""", (run,))
        rows = cur.fetchall()
    count = 0
    for key,sid,revision,digest,entries in rows:
        if sid in (".","..") or "/" in sid:
            continue
        result = continuity(root/".taiko-publications"/sid,entries,sid,revision,digest)
        if result:
            with conn, conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f"score/{run}/{sid}",))
                cur.execute("""UPDATE score.history_recovery SET prior_sequence=%s, prior_version=%s,
                     prior_parent=%s WHERE run_id=%s AND partition_key=%s AND source_id=%s
                     AND baseline_digest=%s AND prior_sequence IS NULL""",(*result,run,key,sid,digest))
                count += cur.rowcount
    return count
