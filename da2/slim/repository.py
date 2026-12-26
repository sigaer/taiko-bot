"""Direct repository for the six-table DA2 slim model.

Current scores are read from chart_score + chart + song.  History and source
provenance are read from score_snapshot on explicit history access.  The
PublicationStore adapter uses the small manifest compatibility helpers only;
it never reads or writes the old compact/EAV or publication-chain tables.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from time import time_ns
from typing import Any, NamedTuple

from psycopg2.extras import Json, execute_values

from .catalog import chart_lookup, integer, legacy_map
from .score import METRICS, canonical_bytes, document_from_state, kind as document_kind, project_rows, source_extra

UNCHANGED = object()


class SlimConflict(ValueError):
    pass


@dataclass(frozen=True)
class CurrentSource:
    source_id: str
    kind: str
    region: str
    last_snapshot_key: str
    extra: dict
    commit_id: str | None
    sequence: int | None
    parent: str | None
    request_hash: str | None
    snapshot_kind: str
    observed_at: Any
    stored_at: Any
    mtime_ns: int | None
    ctime_ns: int | None
    writer_source: str | None
    source_account: str | None

    @property
    def full_state(self):
        return self.snapshot_kind

    @property
    def digest(self):
        # A stable source-state token, not a digest-only publication identity.
        return self.last_snapshot_key


_CURRENT_COLUMNS = """
 s.id,s.kind,s.region,s.last_snapshot_key,s.extra,
 sp.kind,sp.observed_at,sp.stored_at,
 sp.payload->'origin'
"""
_CURRENT_FROM = """
 FROM da2_slim.score_source s
 JOIN da2_slim.score_snapshot sp
   ON sp.source_id=s.id AND sp.snapshot_key=s.last_snapshot_key
 WHERE s.extra->>'current_present'='true'
"""


def _current_from_row(row):
    (source_id, kind, region, key, extra, snapshot_kind, observed_at, stored_at, origin) = row
    origin = origin or {}
    return CurrentSource(
        source_id=source_id, kind=kind, region=region, last_snapshot_key=key,
        extra=dict(extra or {}), commit_id=origin.get("commit_id"),
        sequence=origin.get("sequence"), parent=origin.get("parent"),
        request_hash=origin.get("request_hash"), snapshot_kind=snapshot_kind,
        observed_at=observed_at, stored_at=stored_at,
        mtime_ns=origin.get("mtime_ns"), ctime_ns=origin.get("ctime_ns"),
        writer_source=origin.get("writer_source") or (extra or {}).get("writer_source"),
        source_account=origin.get("source_account") or (extra or {}).get("source_account"),
    )


def current_source(cursor, source_id):
    cursor.execute(f"SELECT {_CURRENT_COLUMNS} {_CURRENT_FROM} AND s.id=%s", (source_id,))
    row = cursor.fetchone()
    return _current_from_row(row) if row else None


def current_sources(cursor, sources=None):
    if sources is not None:
        sources = list(dict.fromkeys(sources))
        if not sources:
            return {}
        cursor.execute(f"SELECT {_CURRENT_COLUMNS} {_CURRENT_FROM} AND s.id=ANY(%s)", (sources,))
    else:
        cursor.execute(f"SELECT {_CURRENT_COLUMNS} {_CURRENT_FROM}")
    result = {}
    for row in cursor:
        item = _current_from_row(row)
        if item.source_id in result:
            raise SlimConflict("duplicate current source")
        result[item.source_id] = item
    return result


def source_row(cursor, source_id, *, lock=False):
    cursor.execute(
        "SELECT id,kind,region,last_snapshot_key,extra FROM da2_slim.score_source WHERE id=%s"
        + (" FOR UPDATE" if lock else ""),
        (source_id,),
    )
    row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": row[0], "kind": row[1], "region": row[2],
        "last_snapshot_key": row[3], "extra": dict(row[4] or {}),
    }


def ensure_source(cursor, source_id, kind, region, *, extra=None, create=True):
    row = source_row(cursor, source_id, lock=True)
    if row is not None:
        return row
    if not create:
        return None
    extra = dict(extra or {})
    extra.setdefault("current_present", False)
    cursor.execute(
        """INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra)
           VALUES (%s,%s,%s,NULL,%s)""",
        (source_id, kind, region, Json(extra)),
    )
    return {"id": source_id, "kind": kind, "region": region, "last_snapshot_key": None, "extra": extra}


def _current_projection(cursor, source_id, extra, song_id=None):
    """Stream the joined columns directly into the public score document."""
    query = (
        "SELECT c.song_id,c.course,c.side,"
        + ",".join("cs." + name for name in METRICS)
        + ",cs.extra FROM da2_slim.chart_score cs JOIN da2_slim.chart c ON c.id=cs.chart_id "
        "WHERE cs.source_id=%s"
    )
    args = [source_id]
    if song_id is not None:
        query += " AND c.song_id=%s"
        args.append(song_id)
    query += " ORDER BY c.song_id,c.course,c.side"
    cursor.execute(query, args)
    return document_from_state(extra, cursor)


def current_document(cursor, source_id, *, song_id=None, songs_only=False, title_only=False):
    source = source_row(cursor, source_id)
    if source is None or not source["extra"].get("current_present", False):
        return None
    if title_only:
        profile = source["extra"].get("profile") or {}
        costume = profile.get("gameCostume") if isinstance(profile, dict) else None
        title = costume.get("title") if isinstance(costume, dict) else ""
        return {"found": True, "title": title or ""}
    document = _current_projection(cursor, source_id, source["extra"], song_id)
    if document is None:
        return None
    if songs_only:
        return {"songs": document.get("songs", [])}
    return document


def current_reference(cursor, source_id):
    source = source_row(cursor, source_id)
    if source is None or not source["extra"].get("current_present", False):
        return None
    if not source["last_snapshot_key"]:
        return None
    cursor.execute(
        """SELECT payload->'origin' FROM da2_slim.score_snapshot
           WHERE source_id=%s AND snapshot_key=%s""",
        (source_id, source["last_snapshot_key"]),
    )
    row = cursor.fetchone()
    if not row:
        return None
    origin = row[0] or {}
    return {
        "kind": source["kind"], "region": source["region"],
        "last_snapshot_key": source["last_snapshot_key"],
        "commit_id": origin.get("commit_id"), "sequence": origin.get("sequence"),
        "mtime_ns": origin.get("mtime_ns"), "ctime_ns": origin.get("ctime_ns"),
    }


def current_for_profile(cursor, source_id, *, title_only=False, song_no=None, aliases=None):
    """Produce the authenticated profile/song projection used by the read socket."""
    source = source_row(cursor, source_id)
    if source is None or not source["extra"].get("current_present", False):
        return {"found": False}
    if title_only:
        return current_document(cursor, source_id, title_only=True)
    canonical = song_no
    if song_no is not None:
        try:
            number = int(song_no)
        except (TypeError, ValueError):
            number = None
        if number is not None and aliases and number in aliases:
            canonical = aliases[number]
        elif number is not None:
            canonical = number
    if canonical is not None:
        document = current_document(cursor, source_id, song_id=canonical, songs_only=True)
        if document is None:
            return {"found": False}
        return {"found": True, "songs": document["songs"], "songNo": canonical}
    document = current_document(cursor, source_id)
    if document is None:
        return {"found": False}
    return {"found": True, "songs": document.get("songs", [])}


# Every payload also holds the score document, so each mention of it unpacks the
# whole document again.  Take the origin once per row, and leave out the
# "runtime:COMMIT:current" rows by key: they are complete documents and never history.
_ORIGINS = """WITH entry AS MATERIALIZED (
               SELECT payload->'origin' AS origin, stored_at, snapshot_key
               FROM da2_slim.score_snapshot
               WHERE source_id=%s AND snapshot_key NOT LIKE 'runtime:%%:current')
           """


def state_token(cursor, source_id):
    """Row versions behind a manifest. Equal tokens mean that nothing it reads has changed."""
    cursor.execute(
        """SELECT (SELECT ARRAY[xmin::text, ctid::text] FROM da2_slim.score_source WHERE id=%s),
                  (SELECT md5(string_agg(concat_ws('/', snapshot_key, xmin, ctid), ',' ORDER BY snapshot_key))
                   FROM da2_slim.score_snapshot WHERE source_id=%s)""",
        (source_id, source_id),
    )
    source, snapshots = cursor.fetchone()
    return tuple(source or ()), snapshots


def _history_manifest(cursor, source_id):
    """Latest visible observation per logical name; no score rows are touched."""
    cursor.execute(
        _ORIGINS + """SELECT DISTINCT ON (origin->>'logical_name')
                  origin, stored_at, snapshot_key
           FROM entry
           WHERE origin->>'logical_name' LIKE 'history/%%'
             AND coalesce(origin->>'visible','false')='true'
             AND coalesce(origin->>'deleted','false')<>'true'
           ORDER BY origin->>'logical_name',
                    coalesce((origin->>'sequence')::bigint,-1) DESC,
                    stored_at DESC, snapshot_key DESC""",
        (source_id,),
    )
    result = {}
    for origin, stored_at, snapshot_key in cursor:
        origin = origin or {}
        name = origin.get("logical_name")
        digest = origin.get("content_sha256")
        size = origin.get("content_bytes")
        if not name or not digest or size is None:
            continue
        result[name] = (origin, stored_at, snapshot_key)
    return result


def _history_ref(origin, stored_at):
    mtime = origin.get("mtime_ns")
    ctime = origin.get("ctime_ns")
    if mtime is None:
        mtime = int(stored_at.timestamp() * 1e9) if stored_at else time_ns()
    if ctime is None:
        ctime = mtime
    return {
        "sha256": origin["content_sha256"],
        "bytes": int(origin["content_bytes"]),
        "mtime": mtime / 1e9,
        "ctime": ctime / 1e9,
    }


class State(NamedTuple):
    """A manifest with the material it was built from."""
    manifest: dict | None
    document: dict | None = None
    raw: bytes | None = None
    keys: dict = {}
    legacy_identity_rows: tuple[dict, ...] = ()


def _legacy_identities(cursor, source, origin):
    """Recover identity conflicts that old projectors dropped from chart_score.

    The full live document and its digest still come from chart_score. Look
    only at the exact head's stored observation, even if it was a delta.
    """
    if origin.get("duplicates_checked") is True:
        return ()
    if (origin.get("logical_name") != "current" or origin.get("deleted")
            or origin.get("source") not in ("runtime", "legacy")):
        raise SlimConflict("invalid origin for current scores")
    cursor.execute("""SELECT (payload->'data')::text FROM da2_slim.score_snapshot
                      WHERE source_id=%s AND snapshot_key=%s
                        AND payload#>>'{origin,commit_id}'=%s""",
                   (source["id"], source["last_snapshot_key"], origin.get("commit_id")))
    item = cursor.fetchone()
    raw = item[0].encode("utf-8") if item and item[0] else b""
    if (not raw or len(raw) != origin.get("content_bytes")
            or sha256(raw).hexdigest() != origin.get("content_sha256")):
        raise SlimConflict("invalid stored current observation")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("songs"), list):
        raise SlimConflict("invalid stored song list")
    rows = []
    for row in data["songs"]:
        if not isinstance(row, dict):
            continue
        identity = {k: row[k] for k in ("song_no", "song_id", "level", "side", "_duplicate_chart") if k in row}
        for key in ("song_no", "song_id", "level"):
            if key in identity and isinstance(identity[key], str):
                try:
                    identity[key] = integer(identity[key])
                except ValueError:
                    pass
        rows.append(identity)
    return tuple(rows)


def manifest(cursor, source_id):
    return state(cursor, source_id).manifest


def state(cursor, source_id, *, include_history=True):
    """Rebuild the current projection, optionally including every visible history entry."""
    source = source_row(cursor, source_id)
    if source is None:
        return State(None)
    document = (_current_projection(cursor, source_id, source["extra"])
                if source["extra"].get("current_present", False) else None)
    # A deleted score still has a deletion receipt as its last token.
    if not source["last_snapshot_key"]:
        return State(None)
    cursor.execute(
        """SELECT payload->'origin',stored_at,kind FROM da2_slim.score_snapshot
           WHERE source_id=%s AND snapshot_key=%s""",
        (source_id, source["last_snapshot_key"]),
    )
    row = cursor.fetchone()
    if not row:
        return State(None)
    current_origin, current_stored, kind = row[0] or {}, row[1], row[2]
    raw, keys = None, {}
    files, mtimes, ctimes = {}, {}, {}
    if document is not None:
        raw = canonical_bytes(document)
        files["current"] = {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
        mtimes["current"] = (current_origin.get("mtime_ns") or int((current_stored or 0).timestamp() * 1e9)) / 1e9
        ctimes["current"] = (current_origin.get("ctime_ns") or current_origin.get("mtime_ns")
                            or int((current_stored or 0).timestamp() * 1e9)) / 1e9
    history = _history_manifest(cursor, source_id) if include_history else {}
    for name, (origin, stored_at, key) in history.items():
        ref = _history_ref(origin, stored_at)
        files[name] = {"sha256": ref["sha256"], "bytes": ref["bytes"]}
        keys[ref["sha256"]] = key
        mtimes[name] = ref["mtime"]
        ctimes[name] = ref["ctime"]
    result = {
        "schema": 1,
        "identity": source_id,
        "sequence": current_origin.get("sequence", 0) or 0,
        "commitId": current_origin.get("commit_id") or sha256(source_id.encode()).hexdigest()[:32],
        "files": files,
        "fileMtimes": mtimes,
        "fileCtimes": ctimes,
        "lastSnapshotKey": source["last_snapshot_key"],
    }
    if current_origin.get("parent"):
        result["previousCommitId"] = current_origin["parent"]
    if current_origin.get("request_hash"):
        result["requestHash"] = current_origin["request_hash"]
    if current_origin.get("dependency_hash"):
        result["dependencyHash"] = current_origin["dependency_hash"]
    if not include_history and (kind == "delta" or current_origin.get("kind") == "delta"):
        result["partialCurrent"] = True
    identities = () if include_history or document is None else _legacy_identities(cursor, source, current_origin)
    return State(result, document, raw, keys, identities)


def empty_adoption(source_id):
    return {
        "schema": 1, "identity": source_id, "sequence": 0,
        "commitId": sha256(("slim-adopt/" + source_id).encode()).hexdigest()[:32],
        "files": {}, "fileMtimes": {}, "fileCtimes": {},
    }


# Old managed migrations assigned the head commit to every observation
# without its own business revision. This includes superseded, invisible
# seals. A genuine managed receipt has its own exact revision, even when
# it is no longer visible. A headless current-only seal has a derived ID.
_RECEIPT_ORIGIN = """(o->>'source'='runtime' OR (
    o->>'source'='legacy' AND (
        o->>'revision'=o->>'commit_id'
        OR o->>'storage_kind'='current_only' AND o->>'visible'='true')))"""


def receipt(cursor, source_id, commit_id, *, current_only=False):
    current = current_source(cursor, source_id)
    if current is not None and current.commit_id == commit_id:
        return state(cursor, source_id, include_history=not current_only).manifest
    # Normal current snapshots have a primary key derived from the commit.
    # Avoid decoding all historical JSON payloads to find a recent parent.
    cursor.execute(
        """SELECT payload->'origin',stored_at,kind,snapshot_key FROM da2_slim.score_snapshot
           WHERE source_id=%s AND snapshot_key=%s
             AND payload#>>'{origin,commit_id}'=%s
             AND payload#>>'{origin,source}'='runtime'
             AND payload#>>'{origin,logical_name}'='current'""",
        (source_id, f"runtime:{commit_id}:current", commit_id),
    )
    row = cursor.fetchone()
    keyed = bool(row and row[0].get("source") == "runtime")
    if not row:
        # Legacy observations and explicit delta writes have independent keys.
        cursor.execute(
            f"""SELECT o,stored_at,kind,snapshot_key FROM (
                    SELECT payload->'origin' AS o,stored_at,kind,snapshot_key
                    FROM da2_slim.score_snapshot WHERE source_id=%s OFFSET 0) entry
                WHERE o->>'commit_id'=%s AND o->>'logical_name'='current' AND {_RECEIPT_ORIGIN}
                ORDER BY stored_at DESC LIMIT 1""",
            (source_id, commit_id),
        )
        row = cursor.fetchone()
    if not row:
        # The initial empty adoption has no snapshot. Only an actual first
        # publication referring to that exact empty receipt can prove it.
        empty = empty_adoption(source_id)
        if commit_id == empty["commitId"]:
            cursor.execute(
                """SELECT 1 FROM da2_slim.score_snapshot WHERE source_id=%s
                   AND payload#>>'{origin,source}'='runtime'
                   AND payload#>>'{origin,logical_name}'='current'
                   AND payload#>>'{origin,sequence}'='1'
                   AND payload#>>'{origin,parent}'=%s LIMIT 1""", (source_id, commit_id),
            )
            if cursor.fetchone():
                return empty
        raise FileNotFoundError("No receipt for this commit")
    origin, stored_at = row[0] or {}, row[1]
    files, mtimes, ctimes = {}, {}, {}
    if origin.get("current_present", True):
        digest = origin.get("content_sha256")
        size = origin.get("content_bytes")
        if digest and size is not None:
            files["current"] = {"sha256": digest, "bytes": int(size)}
            mtime = origin.get("mtime_ns") or int(stored_at.timestamp() * 1e9)
            ctime = origin.get("ctime_ns") or mtime
            mtimes["current"] = mtime / 1e9
            ctimes["current"] = ctime / 1e9
    if not current_only:
        _receipt_history(cursor, source_id, origin, keyed, files, mtimes, ctimes)
    result = {
        "schema": 1, "identity": source_id,
        "sequence": origin.get("sequence", 0) or 0,
        "commitId": commit_id,
        "files": files, "fileMtimes": mtimes, "fileCtimes": ctimes,
    }
    if current_only:
        # A parent under a read-only lease can look up its own object
        # by this exact source-scoped key. Still check length and hash.
        result["lastSnapshotKey"] = row[3]
    if row[2] == "delta" or current_only and origin.get("kind") == "delta":
        result["partialCurrent"] = True
    if origin.get("parent"):
        result["previousCommitId"] = origin["parent"]
    if origin.get("request_hash"):
        result["requestHash"] = origin["request_hash"]
    if current_only and origin.get("dependency_hash"):
        result["dependencyHash"] = origin["dependency_hash"]
    return result


def _receipt_history(cursor, source_id, origin, keyed, files, mtimes, ctimes):
    # Runtime history uses runtime:<commit>:history/<file>. Restrict keys
    # first, then verify the origin.
    commit_id = origin["commit_id"]
    pattern = f"runtime:{commit_id}:history/%" if keyed else "%"
    cursor.execute(
        """SELECT payload->'origin',stored_at FROM da2_slim.score_snapshot
           WHERE source_id=%s AND snapshot_key LIKE %s
             AND payload->'origin'->>'commit_id'=%s
             AND (payload->'origin'->>'logical_name') LIKE 'history/%%'
             AND coalesce(payload->'origin'->>'deleted','false')<>'true'
           ORDER BY payload->'origin'->>'logical_name'""",
        (source_id, pattern, commit_id),
    )
    for entry, stored in cursor:
        entry = entry or {}
        if origin.get("source") == "legacy":
            # A migrated head had a certified visible set. Do not resurrect
            # suppressed baselines or files from a different sealed revision.
            if (entry.get("revision") != origin.get("revision")
                    or origin.get("visible") and not entry.get("visible")):
                continue
        name = entry.get("logical_name")
        digest = entry.get("content_sha256")
        size = entry.get("content_bytes")
        if not name or not digest or size is None:
            continue
        files[name] = {"sha256": digest, "bytes": int(size)}
        mtime = entry.get("mtime_ns") or int(stored.timestamp() * 1e9)
        ctime = entry.get("ctime_ns") or mtime
        mtimes[name] = mtime / 1e9
        ctimes[name] = ctime / 1e9


def _current_digest(cursor, source_id):
    document = current_document(cursor, source_id)
    if document is None:
        return None
    return sha256(canonical_bytes(document)).hexdigest()


_SCORE_ORIGIN = f"""o->>'logical_name'='current' AND {_RECEIPT_ORIGIN}
                    AND o->>'current_present'='true' AND o->>'deleted'='false'"""
_LIVE_NAME = f"""SELECT 1 FROM (SELECT sp.payload->'origin' AS o {_CURRENT_FROM}
                         AND s.id=%s OFFSET 0) entry
                  WHERE {_SCORE_ORIGIN} AND o->>'commit_id'=%s"""
_NAME = f"""SELECT 1 FROM (SELECT payload->'origin' AS o FROM da2_slim.score_snapshot
                    WHERE source_id=%s {{}} OFFSET 0) entry
           WHERE {_SCORE_ORIGIN} AND (
                 o->>'commit_id'=%s AND %s IN (o->>'content_sha256',o->>'source_digest')
              OR o->>'parent'=%s AND o->>'parent_object'=%s) LIMIT 1"""
_RECENT_NAMES = _NAME.format("""AND snapshot_key IN (%s,%s,
              (SELECT last_snapshot_key FROM da2_slim.score_source WHERE id=%s))""")
_ALL_NAMES = _NAME.format("")


def names_object(cursor, source_id, commit_id, digest):
    """Whether DIGEST is a recorded name of this exact publication's score object."""
    if (not isinstance(commit_id, str) or not re.fullmatch("[a-f0-9]{32}", commit_id)
            or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)):
        return False
    # A just-superseded publication's stored and submitted names are on
    # the publication itself; the name of its former live view is recorded
    # on the new head. Only their keys are hints. Always verify the origin,
    # including the commit (or parent), and restrict it to this score source.
    names = (commit_id, digest, commit_id, digest)
    cursor.execute(_RECENT_NAMES, (source_id, f"runtime:{commit_id}:current",
                                   f"legacy-observation:{commit_id}:0", source_id, *names))
    if cursor.fetchone():
        return True
    # Older descendants, migrated snapshots and deltas use other keys.
    cursor.execute(_ALL_NAMES, (source_id, *names))
    if cursor.fetchone():
        return True
    cursor.execute(_LIVE_NAME, (source_id, commit_id))
    return bool(cursor.fetchone() and _current_digest(cursor, source_id) == digest)


_STORED_OBJECT = """SELECT {} FROM da2_slim.score_snapshot
       WHERE source_id=%s AND payload->'origin'->>'content_sha256'=%s LIMIT 1"""


def _current_object(cursor, source_id, digest):
    document = current_document(cursor, source_id)
    if document is None:
        return None, None
    raw = canonical_bytes(document)
    return (document, raw) if sha256(raw).hexdigest() == digest else (None, None)


_KEYED_OBJECT = """SELECT {} FROM da2_slim.score_snapshot
       WHERE source_id=%s AND snapshot_key=%s"""


def _stored(cursor, source_id, digest, key, column):
    """One stored observation: by primary key when a manifest already named it, else by content."""
    if key is not None:
        cursor.execute(_KEYED_OBJECT.format(column), (source_id, key))
    else:
        cursor.execute(_STORED_OBJECT.format(column), (source_id, digest))
    return cursor.fetchone()


def read_object(cursor, source_id, digest, *, key=None):
    # A stored observation is found by its content hash.  The live current has
    # no stored bytes: learning its digest means rebuilding the document, so
    # look there only when no observation matches.  A history reader asks for
    # every file of a source, and must not rebuild the current for each one.
    row = _stored(cursor, source_id, digest, key, "(payload->'data')::text")
    if row and row[0] is not None:
        return row[0].encode("utf-8")
    _, raw = _current_object(cursor, source_id, digest)
    if raw is None:
        raise FileNotFoundError("Missing score object")
    return raw


def document_by_digest(cursor, source_id, digest, *, key=None):
    row = _stored(cursor, source_id, digest, key, "payload->'data'")
    if row:
        return row[0]
    document, _ = _current_object(cursor, source_id, digest)
    if document is None:
        raise FileNotFoundError("Missing score document")
    return document


def _fill_content_hashes(cursor, source_id, keys):
    if not keys:
        return
    cursor.execute(
        """UPDATE da2_slim.score_snapshot
           SET payload = jsonb_set(
               jsonb_set(payload,'{origin,content_sha256}',
                 to_jsonb(encode(sha256(convert_to((payload->'data')::text,'UTF8')),'hex')),true),
               '{origin,content_bytes}',
               to_jsonb(octet_length(convert_to((payload->'data')::text,'UTF8'))),true)
           WHERE source_id=%s AND snapshot_key=ANY(%s)""",
        (source_id, list(keys)),
    )


def _insert_snapshot(cursor, source_id, key, kind, data, origin):
    origin = dict(origin)
    cursor.execute(
        """INSERT INTO da2_slim.score_snapshot(source_id,snapshot_key,kind,observed_at,payload)
           VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT(source_id,snapshot_key) DO NOTHING""",
        (source_id, key, kind, origin.pop("_observed_at", None),
         Json({"data": data, "origin": origin})),
    )
    _fill_content_hashes(cursor, source_id, [key])


def _set_history_visibility(cursor, source_id, active):
    """Only history files present in the new manifest remain visible."""
    cursor.execute(
        _ORIGINS + """SELECT snapshot_key, origin->>'logical_name' FROM entry
           WHERE origin->>'logical_name' LIKE 'history/%%'
             AND coalesce(origin->>'visible','false')='true'""",
        (source_id,),
    )
    active = set(active or ())
    for key, name in cursor.fetchall():
        if name not in active:
            cursor.execute(
                """UPDATE da2_slim.score_snapshot
                   SET payload = jsonb_set(jsonb_set(payload,'{origin,visible}','false'::jsonb,true),
                                           '{origin,deleted}','true'::jsonb,true)
                   WHERE source_id=%s AND snapshot_key=%s""",
                (source_id, key),
            )


def _history_document_kind(document):
    return document_kind(document)


def write_publication(
    cursor, source_id, *, commit_id, sequence, parent=None, request_hash=None,
    current=UNCHANGED, history=None, active_history=None, current_snapshot_key=None,
    history_times=None, current_times=None, dependency_hash=None,
    writer_source=None, source_account=None, expected_base=None, submitted=None, parent_object=None,
):
    """Persist one current-state change and/or history observations.

    A current change advances the source token and commit.  A history-only
    publication stores the observations without inventing a new current
    publication or rewriting chart_score.
    """
    source = source_row(cursor, source_id, lock=True)
    if source is None:
        raise SlimConflict("unknown score source")
    source_extra_value = dict(source["extra"] or {})
    current_changed = current is not UNCHANGED
    current_key = None
    if current_changed:
        if not commit_id:
            raise SlimConflict("current write requires a request/commit key")
        key_base = current_snapshot_key or f"runtime:{commit_id}:current"
        cursor.execute(
            """SELECT payload->'data',payload->'origin'->>'current_present'
               FROM da2_slim.score_snapshot WHERE source_id=%s AND snapshot_key=%s""",
            (source_id, key_base),
        )
        prior = cursor.fetchone()
        if prior is not None:
            desired = {} if current is None else current
            cursor.execute(
                """SELECT payload->'data'=%s::jsonb FROM da2_slim.score_snapshot
                   WHERE source_id=%s AND snapshot_key=%s""",
                (Json(desired), source_id, key_base),
            )
            if cursor.fetchone()[0]:
                return manifest(cursor, source_id)
            raise SlimConflict("request key reused with different payload")
        if source_extra_value.get("deleted") or source_extra_value.get("excluded"):
            raise SlimConflict("source was deleted")
        if expected_base is not None and source["last_snapshot_key"] != expected_base:
            raise SlimConflict("stale score baseline")
    elif expected_base is not None and source["last_snapshot_key"] != expected_base:
        raise SlimConflict("stale score baseline")
    if current_changed:
        if current is None:
            cursor.execute("DELETE FROM da2_slim.chart_score WHERE source_id=%s", (source_id,))
            extra = {
                key: value for key, value in source_extra_value.items()
                if key in ("storage_kind", "source_account", "writer_source")
            }
            extra.update({"current_present": False, "deleted": True})
            origin = {
                "source": "runtime", "logical_name": "current", "current_present": False,
                "commit_id": commit_id, "sequence": sequence, "parent": parent,
                "request_hash": request_hash, "kind": "unknown", "full_state": "delta",
                "visible": True, "deleted": True, "recovered": False, "mtime_ns": time_ns(),
                "ctime_ns": time_ns(),
            }
            _insert_snapshot(cursor, source_id, key_base, "unknown", {}, origin)
            cursor.execute(
                "UPDATE da2_slim.score_source SET extra=%s,last_snapshot_key=%s WHERE id=%s",
                (Json(extra), key_base, source_id),
            )
            current_key = key_base
        else:
            if not isinstance(current, dict) or not isinstance(current.get("songs"), list):
                raise SlimConflict("current publication is not a complete score document")
            if current.get("songs_removed"):
                raise SlimConflict("current publication contains removals")
            meta = current.get("_meta")
            if isinstance(meta, dict) and meta.get("full") is False:
                raise SlimConflict("delta document cannot replace current state")
            legacy = legacy_map(cursor)
            cursor.execute("SELECT id FROM da2_slim.song")
            song_ids = {row[0] for row in cursor}
            rows, unmapped, anomalies = project_rows(
                cursor, current, legacy=legacy, songs=song_ids
            )
            cursor.execute("DELETE FROM da2_slim.chart_score WHERE source_id=%s", (source_id,))
            if rows:
                columns = METRICS
                execute_values(
                    cursor,
                    "INSERT INTO da2_slim.chart_score(source_id,chart_id,"
                    + ",".join(columns) + ",extra) VALUES %s",
                    [
                        (source_id, chart_id, *values, Json(extra))
                        for chart_id, *values, extra in rows
                    ],
                    page_size=500,
                )
            meta = meta if isinstance(meta, dict) else {}
            writer = meta.get("source") or writer_source
            account = meta.get("source_account") or meta.get("sourceAccount") or source_account
            extra = source_extra(
                current, current_present=True, writer_source=writer, source_account=account,
                storage_kind=source_extra_value.get("storage_kind"),
            )
            region = source["region"]
            if source["kind"] == "real":
                if writer == "wahlap":
                    region = "cn"
                elif writer == "hiroba":
                    region = "overseas"
            current_times = current_times or {}
            stamp = time_ns()
            origin = {
                "source": "runtime", "logical_name": "current", "current_present": True,
                "commit_id": commit_id, "sequence": sequence, "parent": parent,
                "request_hash": request_hash, "kind": _history_document_kind(current),
                "full_state": _history_document_kind(current), "visible": True,
                "deleted": False, "recovered": False,
                "mtime_ns": current_times.get("mtime_ns") or stamp,
                "ctime_ns": current_times.get("ctime_ns") or stamp,
                "writer_source": writer, "source_account": account,
                "observed_at": meta.get("observed_at"),
                "time_basis": "metadata" if meta.get("observed_at") else None,
                "unmapped": unmapped[:50] if unmapped else [],
                "anomalies": anomalies[:50] if anomalies else [],
                # New chart projections preserve every repeated identity.
                # Read the raw identity fields for old or partially mapped heads.
                "duplicates_checked": not unmapped and not any("song_id" in row for row in current["songs"]),
            }
            # The live manifest names a document rebuilt from the chart rows and a
            # superseded receipt names the stored one, so one commit has several
            # digests. Keep the two that cannot be recomputed later.
            if submitted:
                origin["source_digest"], origin["source_bytes"] = submitted["sha256"], submitted["bytes"]
            if parent_object:
                origin["parent_object"] = parent_object
            if dependency_hash:
                origin["dependency_hash"] = dependency_hash
            observed = origin.get("observed_at")
            from .score import observation_time
            parsed = observation_time(observed)
            if parsed is not None:
                origin["_observed_at"] = parsed
            _insert_snapshot(cursor, source_id, key_base, origin["kind"], current, origin)
            cursor.execute(
                "UPDATE da2_slim.score_source SET extra=%s,last_snapshot_key=%s,region=%s WHERE id=%s",
                (Json(extra), key_base, region, source_id),
            )
            current_key = key_base
        source_extra_value = extra
    # History observations are appended independently from the current state.
    if not current_changed and (source_extra_value.get("deleted")
                                or source_extra_value.get("excluded")):
        raise SlimConflict("source was deleted")
    if history:
        for name, document in sorted(history.items()):
            if not isinstance(name, str) or not name.startswith("history/"):
                raise SlimConflict("invalid history key")
            base = f"runtime:{commit_id}:{name}" if commit_id else f"runtime:{name}:{time_ns()}"
            if document is None:
                cursor.execute(
                    """UPDATE da2_slim.score_snapshot
                       SET payload=jsonb_set(jsonb_set(payload,'{origin,visible}','false'::jsonb,true),
                                             '{origin,deleted}','true'::jsonb,true)
                       WHERE source_id=%s AND payload->'origin'->>'logical_name'=%s""",
                    (source_id, name),
                )
                continue
            kind = _history_document_kind(document)
            times = (history_times or {}).get(name, {})
            stamp = time_ns()
            origin = {
                "source": "runtime", "logical_name": name, "commit_id": commit_id,
                "sequence": sequence, "parent": parent, "request_hash": request_hash,
                "kind": kind, "full_state": kind, "visible": True, "deleted": False,
                "recovered": False, "mtime_ns": times.get("mtime_ns", stamp),
                "ctime_ns": times.get("ctime_ns", stamp), "writer_source": writer_source,
                "source_account": source_account,
            }
            cursor.execute(
                """SELECT payload->'data' FROM da2_slim.score_snapshot
                   WHERE source_id=%s AND snapshot_key=%s""",
                (source_id, base),
            )
            existing = cursor.fetchone()
            if existing is not None:
                cursor.execute(
                    """SELECT payload->'data'=%s::jsonb FROM da2_slim.score_snapshot
                       WHERE source_id=%s AND snapshot_key=%s""",
                    (Json(document), source_id, base),
                )
                if cursor.fetchone()[0]:
                    continue
                raise SlimConflict("history request key reused with different data")
            cursor.execute(
                """UPDATE da2_slim.score_snapshot
                   SET payload=jsonb_set(payload,'{origin,visible}','false'::jsonb,true)
                   WHERE source_id=%s AND payload->'origin'->>'logical_name'=%s
                     AND coalesce(payload->'origin'->>'visible','false')='true'""",
                (source_id, name),
            )
            _insert_snapshot(cursor, source_id, base, kind, document, origin)
    if active_history is not None:
        _set_history_visibility(cursor, source_id, active_history)
    if not current_changed and dependency_hash:
        set_dependency_hash(cursor, source_id, dependency_hash)
    return manifest(cursor, source_id)


def set_dependency_hash(cursor, source_id, dependency_hash):
    """Record a merged dependency receipt without manufacturing a new observation."""
    source = source_row(cursor, source_id, lock=True)
    if source is None or not source["last_snapshot_key"]:
        raise SlimConflict("source has no current state")
    if source["extra"].get("deleted") or source["extra"].get("excluded"):
        raise SlimConflict("source was deleted")
    if dependency_hash:
        cursor.execute(
            """UPDATE da2_slim.score_snapshot
               SET payload=jsonb_set(payload,'{origin,dependency_hash}',to_jsonb(%s::text),true)
               WHERE source_id=%s AND snapshot_key=%s""",
            (dependency_hash, source_id, source["last_snapshot_key"]),
        )
    else:
        cursor.execute(
            """UPDATE da2_slim.score_snapshot
               SET payload=payload #- '{origin,dependency_hash}'
               WHERE source_id=%s AND snapshot_key=%s""",
            (source_id, source["last_snapshot_key"]),
        )
    return manifest(cursor, source_id)


def _chart_id(cursor, row, songs, legacy, charts):
    from .score import integer

    try:
        song_number = integer(row["song_no"])
    except (KeyError, TypeError, ValueError):
        return None
    song_id = legacy.get(song_number, song_number)
    try:
        course = integer(row["level"])
    except (KeyError, TypeError, ValueError):
        return None
    side = str(row.get("side", "single")).lower()
    if song_id not in songs or course not in range(1, 6) or side not in ("single", "p1", "p2"):
        return None
    return charts.get((song_id, course, side))


def write_delta(
    cursor, source_id, *, request_key, commit_id, sequence, parent=None, request_hash=None,
    expected_base=None, rows=(), deletes=(), source_updates=None,
):
    """Apply an explicit incremental update without overwriting unmentioned fields.

    ``rows`` carry only the metrics/extension fields supplied by the caller;
    a present key with SQL NULL clears that field.  ``deletes`` is an iterable
    of ``(song_no, level, side)``.  Missing fields are never touched.
    """
    if not request_key or not commit_id:
        raise SlimConflict("delta write requires request and commit keys")
    source = source_row(cursor, source_id, lock=True)
    if source is None:
        raise SlimConflict("unknown score source")
    extra_state = dict(source["extra"] or {})
    if (extra_state.get("deleted") or extra_state.get("excluded")
            or not extra_state.get("current_present", False)):
        raise SlimConflict("source was deleted")
    if expected_base is not None and source["last_snapshot_key"] != expected_base:
        raise SlimConflict("stale score baseline")
    data = {"_meta": {"full": False}, "songs": list(rows), "songs_removed": [list(item) for item in deletes]}
    if source_updates:
        data.update(source_updates)
    cursor.execute(
        """SELECT payload->'data'=%s::jsonb FROM da2_slim.score_snapshot
           WHERE source_id=%s AND snapshot_key=%s""",
        (Json(data), source_id, request_key),
    )
    prior = cursor.fetchone()
    if prior is not None:
        if prior[0]:
            return manifest(cursor, source_id)
        raise SlimConflict("request key reused with different payload")
    legacy = legacy_map(cursor)
    cursor.execute("SELECT id FROM da2_slim.song")
    song_ids = {row[0] for row in cursor}
    charts = chart_lookup(cursor)
    for row in rows:
        chart_id = _chart_id(cursor, row, song_ids, legacy, charts)
        if chart_id is None:
            raise SlimConflict("incremental row has no catalog chart")
        assignments, args = [], []
        for name in METRICS:
            if name not in row:
                continue
            value = row[name]
            if value is not None and not (type(value) is int and -(2**63) <= value < 2**63):
                raise SlimConflict("invalid incremental metric")
            assignments.append(name + "=%s")
            args.append(value)
        extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
        for name, value in extra.items():
            if name in ("song_no", "level", "side") or name in METRICS:
                raise SlimConflict("incremental extra duplicates a standard field")
            assignments.append("extra=jsonb_set(extra,%s::text[],%s::jsonb,true)")
            args.extend([[name], Json(value)])
        if not assignments:
            continue
        cursor.execute(
            "UPDATE da2_slim.chart_score SET " + ",".join(assignments)
            + " WHERE source_id=%s AND chart_id=%s",
            (*args, source_id, chart_id),
        )
    for song_no, level, side in deletes:
        chart_id = _chart_id(
            cursor, {"song_no": song_no, "level": level, "side": side}, song_ids, legacy, charts
        )
        if chart_id is not None:
            cursor.execute(
                "DELETE FROM da2_slim.chart_score WHERE source_id=%s AND chart_id=%s",
                (source_id, chart_id),
            )
    if source_updates:
        for key, value in source_updates.items():
            if key in ("profile", "achievement", "dojo", "meta", "root"):
                if value is None:
                    extra_state.pop(key, None)
                else:
                    extra_state[key] = value
    stamp = time_ns()
    origin = {
        "source": "runtime", "logical_name": "current", "current_present": True,
        "commit_id": commit_id, "sequence": sequence, "parent": parent,
        "request_hash": request_hash, "kind": "delta", "full_state": "delta",
        "visible": True, "deleted": False, "recovered": False,
        "mtime_ns": stamp, "ctime_ns": stamp,
        "writer_source": extra_state.get("writer_source"),
        "source_account": extra_state.get("source_account"),
    }
    _insert_snapshot(cursor, source_id, request_key, "delta", data, origin)
    cursor.execute(
        "UPDATE da2_slim.score_source SET extra=%s,last_snapshot_key=%s WHERE id=%s",
        (Json(extra_state), request_key, source_id),
    )
    return manifest(cursor, source_id)


def delete_source(cursor, source_id):
    """Explicit source retirement: clear the token, rows, snapshots, then source."""
    source = source_row(cursor, source_id, lock=True)
    if source is None:
        return False
    cursor.execute("UPDATE da2_slim.score_source SET last_snapshot_key=NULL WHERE id=%s", (source_id,))
    cursor.execute("DELETE FROM da2_slim.chart_score WHERE source_id=%s", (source_id,))
    cursor.execute("DELETE FROM da2_slim.score_snapshot WHERE source_id=%s", (source_id,))
    cursor.execute("DELETE FROM da2_slim.score_source WHERE id=%s", (source_id,))
    return True
