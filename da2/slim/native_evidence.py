"""Validate a native observation against the exact current projection in a score lease."""
import json
from hashlib import sha256

from taiko_store.score_content import score_content_hash

from .score import canonical_bytes, document_from_state, project_rows, source_extra


def _submitted(cursor, identity, view):
    # Read the original array order and omitted fields from the very same head.
    # A previous full snapshot cannot stand in for a delta or a later edit.
    cursor.execute(
        """SELECT (p.payload->'data')::text,p.payload->'origin',s.region
             FROM da2_slim.score_source s JOIN da2_slim.score_snapshot p
               ON (p.source_id,p.snapshot_key)=(s.id,s.last_snapshot_key)
            WHERE s.id=%s AND s.last_snapshot_key=%s AND p.kind='full'
              AND s.kind='real' AND s.extra->>'current_present'='true'""",
        (identity, view["lastSnapshotKey"]),
    )
    row = cursor.fetchone()
    if not row:
        return None
    text, origin, region = row
    if (not text or not isinstance(origin, dict)
            or origin.get("commit_id") != view.get("commitId")
            or origin.get("source") not in ("runtime", "legacy")
            or origin.get("logical_name") != "current" or origin.get("current_present") is not True
            or origin.get("kind") != "full" or origin.get("full_state") != "full"
            or origin.get("visible") is not True or origin.get("deleted") or origin.get("recovered")
            or origin.get("source_account") != identity):
        return None
    raw = text.encode("utf-8")
    if len(raw) != origin.get("content_bytes") or sha256(raw).hexdigest() != origin.get("content_sha256"):
        return None
    doc = json.loads(raw)
    if not isinstance(doc, dict) or not isinstance(doc.get("songs"), list) or doc.get("songs_removed"):
        return None
    meta = doc.get("_meta")
    source = {"cn": "wahlap", "overseas": "hiroba"}.get(region)
    if (not source or origin.get("writer_source") != source or not isinstance(meta, dict)
            or meta.get("source") != source or meta.get("source_account") != identity
            or meta.get("schema_version") != 2 or meta.get("full") is not True
            or meta.get("merge_topology") != [] or meta.get("imported_via") or meta.get("importedVia")
            or not isinstance(doc.get("profile"), dict) or str(doc["profile"].get("userid")) != identity
            or meta.get("content_sha256") != score_content_hash(doc)):
        return None
    return doc


def verified_native_hash(cursor, identity, view):
    """Return only the validated native fingerprint, never a second copy of player scores."""
    if not view or view.get("identity") != identity or not view.get("lastSnapshotKey"):
        return None
    reference = view["files"].get("current")
    if not reference:
        return None
    doc = _submitted(cursor, identity, view)
    if doc is None:
        return None
    # Use the writer's ID mapping, ordering, column types and null handling.
    # Restrict the lookup to this source, without fetching every chart's extra fields.
    cursor.execute(
        """SELECT c.id,c.song_id,c.course,c.side
             FROM da2_slim.chart_score cs JOIN da2_slim.chart c ON c.id=cs.chart_id
            WHERE cs.source_id=%s AND c.extra->'catalog_active' IS DISTINCT FROM 'false'::jsonb""",
        (identity,),
    )
    keys = {cid: (song, course, side) for cid, song, course, side in cursor}
    if len(doc["songs"]) != len(keys):
        return None
    charts = {key: cid for cid, key in keys.items()}
    rows, missing, anomalies = project_rows(cursor, doc, songs={key[0] for key in charts}, charts=charts)
    if missing or anomalies or len(rows) != len(keys) or any(row[-1].get("_duplicate_chart") for row in rows):
        return None
    rebuilt = document_from_state(source_extra(doc), ((*keys[row[0]], *row[1:]) for row in rows))
    projection = canonical_bytes(rebuilt)
    if len(projection) != reference["bytes"] or sha256(projection).hexdigest() != reference["sha256"]:
        return None
    return doc["_meta"]["content_sha256"]
