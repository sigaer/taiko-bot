"""Prove only the current score from sealed SQL evidence. No history, grant or writer activation."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

import orjson

from .db import laboratory, transaction
from .score_repo import ScoreRepository


@dataclass(frozen=True)
class CurrentProof:
    kind: str
    digest: str
    byte_size: int
    charts: int
    original_hash: str


class Excluded(ValueError):
    """Fixed reason codes only, never a source ID or payload."""


# Unknown reasons never silently grant eligibility. Document issues are allowed
# on historical objects only. Digest-prefixed references identify the object.
HISTORY = {"missing_parent", "orphan_object", "unknown_history_kind", "before_baseline"}
DOCUMENT = {
    "invalid_document",
    "nonstandard_songs",
    "invalid_chart_shape",
    "invalid_chart_key",
    "invalid_metadata",
    "invalid_member",
    "invalid_merge",
    "invalid_topology",
    "nonstandard_counter",
}


def _current_shape(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("songs"), list):
        return False
    meta = doc.get("_meta", {})
    return (
        isinstance(meta, dict)
        and meta.get("full") is not False
        and not doc.get("songs_removed")
        and all(isinstance(doc.get(key, {}), dict) for key in ("profile", "achievement"))
        and all(
            isinstance(song, dict) and song.get("song_no") is not None and song.get("level") is not None
            for song in doc["songs"]
        )
    )


def _match_material(cur, scope, kind, revision, digest, byte_size):
    cur.execute(
        """SELECT logical_name,digest FROM score.material
       WHERE (run_id,partition_key,source_id)=(%s,%s,%s) AND logical_name=ANY(%s)""",
        (*scope, ["head", "current", "objects/" + digest, "commits/" + revision + ".json"]),
    )
    material = dict(cur)
    if material.get("current") != digest:
        raise Excluded("current_projection_mismatch")
    if kind == "legacy":
        cur.execute(
            """SELECT 1 FROM score.commit_record WHERE
                     (run_id,partition_key,source_id)=(%s,%s,%s) LIMIT 1""",
            scope,
        )
        if revision != "legacy" or "head" in material or cur.fetchone():
            raise Excluded("ambiguous_headless")
        return
    cur.execute(
        """SELECT c.manifest_digest,c.sequence,r.original_bytes FROM score.commit_record c
       JOIN score.raw_record r ON (r.run_id,r.partition_key,r.source_id,r.digest)=
       (c.run_id,c.partition_key,c.source_id,c.manifest_digest)
       WHERE (c.run_id,c.partition_key,c.source_id,c.commit_id)=(%s,%s,%s,%s)""",
        (*scope, revision),
    )
    commit = cur.fetchone()
    if not commit or material.get("objects/" + digest) != digest:
        raise Excluded("missing_object")
    manifest_hash, seq, data = commit
    if (
        material.get("commits/" + revision + ".json") != manifest_hash
        or sha256(data).hexdigest() != manifest_hash
    ):
        raise Excluded("commit_mismatch")
    cur.execute(
        """SELECT original_bytes FROM score.raw_record
          WHERE (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s)""",
        (*scope, material.get("head")),
    )
    head = cur.fetchone()
    manifest = orjson.loads(data)
    if (
        not head
        or sha256(head[0]).hexdigest() != material.get("head")
        or orjson.loads(head[0]) != manifest
        or manifest.get("schema") != 1
        or manifest.get("commitId") != revision
        or manifest.get("identity") != scope[2]
        or manifest.get("sequence") != seq
        or manifest["files"].get("current") != {"sha256": digest, "bytes": byte_size}
    ):
        raise Excluded("manifest_mismatch")


def deletion_evidence(cur, run, base=None):
    # Old bundles can lack a manifest and a parseable directory key. The
    # archived root-level "<source>data.json" is still a negative match.
    cur.execute(
        """SELECT b.run_id,b.partition_key,b.source_id,f.logical_name
        FROM score.deleted_bundle b LEFT JOIN score.deleted_file f
          USING(run_id,partition_key,bundle)
        WHERE b.run_id=ANY(%s::uuid[])""",
        ([run, base or run],),
    )
    bundles = defaultdict(list)
    for origin, key, sid, name in cur:
        bundles[origin, key, sid].append(name)
    candidates = set()
    stats = Counter()
    for (_, _, sid), names in bundles.items():
        roots = {
            name.removesuffix("data.json")
            for name in names
            if name and "/" not in name and name.endswith("data.json") and name != "data.json"
        }
        # These keys can only disallow data. They never establish ownership.
        if sid:
            candidates.add(sid)
        candidates.update(roots)
        stats["bundles"] += 1
        stats["with_manifest" if "backup.json" in names else "without_manifest"] += 1
        stats["root_current"] += int(len(roots) == 1)
        if not roots and not sid:
            raise ValueError("deleted bundle has no attributable source key")
        if sid and roots != {sid}:
            stats["conflicting_key"] += 1
    stats["distinct_blocked_keys"] = len(candidates)
    return candidates, stats


def archive_reference(cursor, run, key, source_id):
    """Offline verification may inspect legacy and quarantined partitions."""
    cursor.execute(
        """SELECT s.kind,o.revision,o.digest,o.mtime_ns,o.ctime_ns
      FROM score.source s LEFT JOIN score.head h USING(run_id,partition_key,source_id)
      JOIN score.observation o USING(run_id,partition_key,source_id)
      WHERE (s.run_id,s.partition_key,s.source_id)=(%s,%s,%s) AND s.current_present
       AND o.ordinal=0 AND o.logical_name='current'
       AND ((s.kind='managed' AND h.commit_id=o.revision)
           OR (s.kind='legacy' AND h.commit_id IS NULL AND o.revision='legacy')
           OR (s.kind='current_only' AND h.commit_id IS NULL))
       AND NOT EXISTS(SELECT FROM score.tombstone t WHERE
            (t.run_id,t.partition_key,t.source_id,t.commit_id,t.logical_name)=
            (s.run_id,s.partition_key,s.source_id,o.revision,'current')) LIMIT 2""",
        (run, key, source_id),
    )
    rows = cursor.fetchall()
    if len(rows) > 1:
        raise ValueError("ambiguous current score")
    return rows[0] if rows else None

def prove(cur, run, key, identity, *, base=None, blocked=None):
    """Loader-only evidence check. Call under a fixed snapshot or locked partition."""
    if key != "score/" + sha256(identity.encode()).hexdigest():
        raise Excluded("invalid_partition")
    scope = (run, key, identity)
    cur.execute(
        """SELECT p.status,p.actual_hash FROM score.partition p JOIN score.migration_run m USING(run_id)
        WHERE p.run_id=%s AND p.partition_key=%s AND m.source_system<>'runtime'
          AND p.status IN ('verified','quarantined') AND p.expected_hash=p.actual_hash
          AND p.expected_count=p.imported_count AND p.imported_count>0
          AND p.difference_count=(SELECT count(*) FROM score.difference d
                           WHERE d.run_id=p.run_id AND d.partition_key=p.partition_key)""",
        scope[:2],
    )
    partition = cur.fetchone()
    if not partition:
        raise Excluded("unverified_partition")
    if blocked is None:
        blocked, _ = deletion_evidence(cur, run, base)
    if identity in blocked:
        raise Excluded("deletion_evidence")
    point = archive_reference(cur, *scope)
    if point is None:
        raise Excluded("no_active_current")
    kind, revision, digest, _, _ = point
    if kind not in ("legacy", "managed"):
        raise Excluded("invalid_kind")
    cur.execute("SELECT issue FROM score.difference WHERE run_id=%s AND partition_key=%s", scope[:2])
    reasons = {r[0] for r in cur}
    cur.execute(
        """SELECT issue,reference FROM score.source_gap WHERE
                     (run_id,partition_key,source_id)=(%s,%s,%s)""",
        scope,
    )
    gaps = cur.fetchall()
    if reasons != {row[0] for row in gaps} or (partition[0] == "verified") != (not reasons):
        raise Excluded("unresolved_partition")
    for issue, ref in gaps:
        if issue in HISTORY or (issue == "legacy_current" and kind == "legacy"):
            continue
        if issue in DOCUMENT:
            if ref.split("/")[0] != digest:
                continue
            raise Excluded("invalid_current")
        raise Excluded("unresolved_source")
    cur.execute(
        """SELECT byte_size,original_bytes FROM score.raw_record
        WHERE (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s)""",
        (*scope, digest),
    )
    row = cur.fetchone()
    if not row or len(row[1]) != row[0] or sha256(row[1]).hexdigest() != digest:
        raise Excluded("raw_mismatch")
    size, raw = row
    _match_material(cur, scope, kind, revision, digest, size)
    doc = ScoreRepository.document(cur, *scope, digest)
    if orjson.dumps(doc, option=orjson.OPT_SORT_KEYS) != orjson.dumps(
        orjson.loads(raw), option=orjson.OPT_SORT_KEYS
    ):
        raise Excluded("structured_mismatch")
    if not _current_shape(doc):
        raise Excluded("invalid_current")
    return CurrentProof(
        "headless" if kind == "legacy" else "verified" if not reasons else "managed_current_only",
        digest,
        size,
        len(doc["songs"]),
        partition[1],
    )


def inventory(cur, run, delta):
    cur.execute(
        """SELECT p.partition_key,s.source_id,EXISTS(
        SELECT FROM score.difference d WHERE d.run_id=p.run_id AND d.partition_key=p.partition_key
        AND d.issue='watermark_drift')
        FROM score.partition p LEFT JOIN score.source s USING(run_id,partition_key)
        WHERE p.run_id=%s AND p.partition_key LIKE 'score/%%' ORDER BY p.partition_key COLLATE "C" """,
        (run,),
    )
    rows = cur.fetchall()
    if not rows or len(rows) != len(set(k for k, _, _ in rows)):
        raise ValueError("invalid source inventory")
    if delta:
        cur.execute(
            """SELECT s.partition_key,s.source_id FROM score.source s JOIN score.migration_run m
               USING(run_id) JOIN score.migration_run b ON (m.source_system,m.mapping_version)=
               (b.source_system,b.mapping_version) AND m.created_at>=b.created_at
               WHERE m.run_id=%s AND b.run_id=%s AND m.run_id<>b.run_id""",
            (delta, run),
        )
        replacements = set(cur)
        if not replacements or replacements != {(k, s) for k, s, drift in rows if drift}:
            raise ValueError("delta coverage does not match drifted sources")
    return rows


def check(conn, run, *, delta=None, expected_sources=None):
    run = str(UUID(str(run)))
    delta = str(UUID(str(delta))) if delta else None
    counts = Counter()
    excluded = Counter()
    root = sha256()
    with transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = inventory(cur, run, delta)
        blocked, deleted = deletion_evidence(cur, run, delta)
        if expected_sources is not None and len(rows) != expected_sources:
            raise ValueError("source count mismatch")
        for key, sid, drift in rows:
            counts["sources"] += 1
            if not sid or (drift and not delta):
                excluded["unresolved_watermark" if drift else "missing_source"] += 1
                continue
            try:
                proof = prove(cur, delta if drift else run, key, sid, base=run, blocked=blocked)
            except Excluded as exc:
                excluded[str(exc)] += 1
                continue
            except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
                excluded["invalid_representation"] += 1
                continue
            counts[proof.kind] += 1
            counts["trusted"] += 1
            counts["delta_used"] += int(drift)
            counts["current_bytes"] += proof.byte_size
            counts["charts"] += proof.charts
            root.update(f"{key}\t{proof.kind}\t{proof.digest}\t{proof.byte_size}\n".encode())
    return dict(counts=counts, excluded=excluded, deletions=deleted, sha256=root.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--delta")
    parser.add_argument("--expected-sources", type=int)
    args = parser.parse_args()
    with laboratory() as conn:
        result = check(conn, args.run, delta=args.delta, expected_sources=args.expected_sources)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
