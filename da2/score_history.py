"""PG history index under an existing source lease. Never a writer receipt."""
from hashlib import sha256

from taiko_store.publication import PublicationError


def read_index(repo, receipt):
    if repo.deleted or (not repo.sealed and not receipt):
        return receipt, {}
    cur = repo.cursor
    cur.execute("""SELECT version,baseline_digest,prior_sequence,prior_version,prior_parent,
               files,gaps,matches_current FROM score.history_recovery
        WHERE (run_id,partition_key,source_id)=(%s,%s,%s)""", repo.scope)
    recovery = cur.fetchone()
    if recovery is None:
        return receipt, {}
    version, baseline, prior_sequence, prior_version, parent, files, gaps, matches = recovery
    if repo.sealed:
        ref = repo.sealed
        if baseline != ref["sha256"] or receipt is not None:
            raise PublicationError("Different history baseline")
        # Resume existing practice cursors when available. A headless source
        # has only a content token. Neither authorizes writes.
        receipt = dict(schema=1, identity=repo.identity, sequence=prior_sequence or 0,
                       commitId=prior_version or version[:32],
                       files={"current": {"sha256": baseline, "bytes": ref["bytes"]}},
                       fileMtimes={"current": ref["mtime"]}, fileCtimes={"current": ref["ctime"]})
        if parent:
            receipt["previousCommitId"] = parent
    if "current" not in receipt["files"]:
        return receipt, {}
    cur.execute("""SELECT logical_name,digest,byte_size,mtime_ns,ctime_ns
        FROM score.history_snapshot h WHERE (run_id,partition_key,source_id)=(%s,%s,%s)
        AND NOT EXISTS (SELECT FROM score.tombstone t
            WHERE (t.run_id,t.partition_key,t.source_id,t.logical_name)=
                  (h.run_id,h.partition_key,h.source_id,h.logical_name))
        ORDER BY ordinal""", repo.scope)
    old = {}
    for key, digest, size, mt, ct in cur:
        if key not in receipt["files"]:
            old[key] = receipt["files"][key] = {"sha256": digest, "bytes": size}
            receipt["fileMtimes"][key] = mt / 1e9
            receipt["fileCtimes"][key] = ct / 1e9
    if matches and old and len(old) == files - gaps:
        # During cutover the first sync saved a full copy of the previous
        # current. Suppress only a proven duplicate, retaining its receipt.
        for key in receipt["files"].keys() - old.keys():
            if key.startswith("history/") and "_legacy-baseline_" + baseline[:16] in key:
                import json
                doc = json.loads(repo.read_object(receipt["files"][key]))
                if (doc.get("_meta") or {}).get("baseline_original_sha256") == baseline:
                    for field in ("files", "fileMtimes", "fileCtimes"):
                        receipt[field].pop(key, None)
    repo.store._validate_manifest(receipt)
    return receipt, old


def read_bytes(repo, key, ref):
    repo.cursor.execute("""SELECT payload::text FROM score.history_snapshot WHERE
        (run_id,partition_key,source_id,logical_name)=(%s,%s,%s,%s)""", (*repo.scope, key))
    row = repo.cursor.fetchone()
    raw = row[0].encode() if row else b""
    if len(raw) != ref["bytes"] or sha256(raw).hexdigest() != ref["sha256"]:
        raise PublicationError("History snapshot mismatch")
    return raw


def record_removals(repo, commit, replace, changes):
    # Removing/replacing history must not reveal an older imported version.
    keys = [k for k, v in changes.items() if v is None and k.startswith("history/")]
    if replace or keys:
        repo.cursor.execute("""INSERT INTO score.tombstone
            SELECT run_id,partition_key,source_id,%s,logical_name FROM score.history_snapshot
            WHERE (run_id,partition_key,source_id)=(%s,%s,%s)
            AND (%s OR logical_name=ANY(%s)) ON CONFLICT DO NOTHING""",
            (commit, *repo.scope, replace, keys))
