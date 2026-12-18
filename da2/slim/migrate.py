"""One-time migration from the old catalog/score publication model.

The migration runs in one transaction, reads only the old PostgreSQL tables
(never legacy JSON files), and writes the six da2_slim tables.  It reports
explicit unmapped and skipped records and refuses a non-empty target.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import psycopg2
from psycopg2.extras import Json, execute_values

from . import catalog as slim_catalog
from . import score as slim_score
from .legacy import ACTIVE_SEAL_JOIN, CURRENT_RULE

LOCK = "da2-slim-migration"


def _rows(cursor, query, args=()):
    cursor.execute(query, args)
    return cursor.fetchall()


def _catalog_documents(cursor, run):
    cursor.execute(
        "SELECT attributes::text FROM catalog.item WHERE run_id=%s AND name='song_data.json' ORDER BY ordinal",
        (run,),
    )
    songs = [json.loads(row[0]) for row in cursor]
    cursor.execute(
        "SELECT attributes::text FROM catalog.item WHERE run_id=%s AND name='song_data_raw.json' ORDER BY ordinal",
        (run,),
    )
    raw = [json.loads(row[0]) for row in cursor]
    cursor.execute(
        "SELECT convert_from(original_bytes,'UTF8') FROM catalog.dataset WHERE run_id=%s AND name='constants_id_v2.csv'",
        (run,),
    )
    row = cursor.fetchone()
    constants = row[0] if row else ""
    cursor.execute(
        "SELECT attributes::text FROM catalog.item WHERE run_id=%s AND name='ourtaiko_charts.json' ORDER BY ordinal",
        (run,),
    )
    charts = []
    for (encoded,) in cursor:
        value = json.loads(encoded)
        if isinstance(value, list):
            charts.extend(value)
        elif isinstance(value, dict):
            charts.append(value)
    cursor.execute(
        "SELECT legacy_id,current_id FROM catalog.song_alias WHERE run_id=%s", (run,)
    )
    aliases = dict(cursor.fetchall())
    return songs, raw, constants, charts, aliases


def _binding_maps(cursor, run):
    binds = {}
    cursor.execute(
        "SELECT id,source,run_id=%s FROM principal.bind ORDER BY (run_id=%s) DESC",
        (run, run),
    )
    for identity, source, current in cursor:
        if identity not in binds or current:
            binds[identity] = source
    cursor.execute(
        "SELECT taiko_id,source,run_id=%s FROM identity.web_taiko_bindings ORDER BY (run_id=%s) DESC",
        (run, run),
    )
    for identity, source, current in cursor:
        if identity not in binds or current:
            binds[identity] = source
    cursor.execute("SELECT taiko_id FROM identity.taiko_manual_accounts")
    manual = {row[0] for row in cursor}
    return binds, manual


def _classify(source_id, old_kind, meta_source, profile_source, writer_source, binds, manual):
    kind = "real"
    if (
        meta_source == "manual" or profile_source == "manual" or source_id in manual
        or re.fullmatch(r"98[0-9]{16}", source_id)
    ):
        kind = "manual"
    elif meta_source == "merged-bind" or source_id.startswith("u0_"):
        kind = "merged"
    region = "unknown"
    if kind == "real":
        evidence = meta_source if meta_source in ("wahlap", "hiroba") else None
        if evidence is None and writer_source in ("wahlap", "hiroba"):
            evidence = writer_source
        if evidence is None:
            evidence = binds.get(source_id)
        if evidence == "wahlap":
            region = "cn"
        elif evidence == "hiroba":
            region = "overseas"
    return kind, region


def _head_metadata(kind, source_id, revision, digest, business, recoveries):
    if kind == "managed":
        item = business.get((source_id, revision))
        if item:
            return {
                "commit_id": revision, "sequence": item[0], "parent": item[1],
                "request_hash": item[2],
            }
        return {
            "commit_id": revision, "sequence": 0, "parent": None, "request_hash": None,
        }
    recovery = recoveries.get(source_id)
    if recovery:
        row = recovery
        version = row.get("version")
        prior_version = row.get("prior_version")
        commit = prior_version or (version[:32] if version else None)
        if not commit:
            commit = sha256((source_id + "/" + digest).encode()).hexdigest()[:32]
        return {
            "commit_id": commit,
            "sequence": row.get("prior_sequence") or 0,
            "parent": row.get("prior_parent"),
            "request_hash": None,
        }
    return {
        "commit_id": sha256((source_id + "/" + digest).encode()).hexdigest()[:32],
        "sequence": 0, "parent": None, "request_hash": None,
    }


def _install_or_check(conn):
    from .install import install
    install(conn)


def current_query(only_sources=False):
    """Old valid-current sources with their original bytes.

    The seal join states the runtime's ``active_seal`` visibility explicitly;
    see ``da2.slim.legacy`` for why the role-dependent form is wrong here.
    """
    return (
        """
          SELECT s.source_id,s.partition_key,s.kind,o.revision,o.digest,o.full_state,
                 o.writer_source,o.source_account,o.mtime_ns,o.ctime_ns,r.original_bytes
          FROM score.source s
          JOIN score.partition p ON p.run_id=s.run_id AND p.partition_key=s.partition_key
          LEFT JOIN score.head h ON h.run_id=s.run_id AND h.partition_key=s.partition_key
            AND h.source_id=s.source_id
        """
        + ACTIVE_SEAL_JOIN
        + """
          JOIN score.observation o ON o.run_id=s.run_id AND o.partition_key=s.partition_key
            AND o.source_id=s.source_id
          JOIN score.raw_record r ON r.run_id=o.run_id AND r.partition_key=o.partition_key
            AND r.source_id=o.source_id AND r.digest=o.digest
          WHERE s.run_id=%s AND
        """
        + CURRENT_RULE
        + (" AND s.source_id=ANY(%s)" if only_sources else "")
        + " ORDER BY s.source_id"
    )


def load_context(cur, run):
    """Binding, commit and recovery facts shared by every migrated source."""
    binds, manual = _binding_maps(cur, run)
    business = {}
    cur.execute(
        """SELECT source_id,commit_id,sequence,parent_id,request_digest
           FROM score.business_revision WHERE run_id=%s""",
        (run,),
    )
    for source_id, commit_id, sequence, parent, request in cur:
        business[(source_id, commit_id)] = (sequence, parent, request)
    recoveries = {}
    cur.execute(
        """SELECT source_id,baseline_digest,files,gaps,version,verified_at,prior_sequence,
                  prior_version,prior_parent,matches_current
           FROM score.history_recovery WHERE run_id=%s""",
        (run,),
    )
    for row in cur:
        recoveries[row[0]] = {
            "baseline_digest": row[1], "files": row[2], "gaps": row[3],
            "version": row[4], "verified_at": row[5].isoformat() if row[5] else None,
            "prior_sequence": row[6], "prior_version": row[7], "prior_parent": row[8],
            "matches_current": row[9],
        }
    return {"binds": binds, "manual": manual, "business": business, "recoveries": recoveries}


def create_work_tables(cur, business):
    """Transaction-scoped work tables that scope every later statement."""
    cur.execute(
        """CREATE TEMP TABLE slim_migration_source(
               source_id text PRIMARY KEY, old_partition text NOT NULL, old_kind text NOT NULL,
               old_revision text NOT NULL, old_digest text NOT NULL,
               current_snapshot_key text NOT NULL, head_commit_id text NOT NULL,
               head_sequence bigint NOT NULL, head_parent text,
               head_request_hash text, writer_source text, source_account text
           ) ON COMMIT DROP"""
    )
    cur.execute(
        """CREATE TEMP TABLE slim_migration_commit(
               source_id text NOT NULL, commit_id text NOT NULL, sequence bigint NOT NULL,
               parent text, request_hash text, PRIMARY KEY(source_id,commit_id)
           ) ON COMMIT DROP"""
    )
    cur.execute(
        """CREATE TEMP TABLE slim_suppressed_baseline(
               source_id text NOT NULL, logical_name text NOT NULL,
               PRIMARY KEY(source_id,logical_name)
           ) ON COMMIT DROP"""
    )
    execute_values(
        cur,
        "INSERT INTO slim_migration_commit VALUES %s",
        [
            (source_id, commit_id, sequence, parent, request)
            for (source_id, commit_id), (sequence, parent, request) in business.items()
        ],
        page_size=500,
    )


def prepare_source(row, context):
    """Classify one old current row; ``{"invalid": reason}`` when unusable."""
    (source_id, _partition, old_kind, _revision, _digest, _full_state, writer_source,
     source_account, _mtime_ns, _ctime_ns, original) = row
    try:
        document = json.loads(bytes(original))
    except Exception:
        return {"invalid": "invalid_json"}
    if not isinstance(document, dict) or not isinstance(document.get("songs"), list):
        return {"invalid": "nonstandard_document"}
    if document.get("songs_removed"):
        return {"invalid": "current_has_removals"}
    meta = document.get("_meta") if isinstance(document.get("_meta"), dict) else {}
    profile = document.get("profile") if isinstance(document.get("profile"), dict) else {}
    meta_source = meta.get("source")
    kind, region = _classify(
        source_id, old_kind, meta_source, profile.get("_source"), writer_source,
        context["binds"], context["manual"],
    )
    account = source_account or meta.get("source_account") or meta.get("sourceAccount")
    writer = writer_source or meta_source
    extra = slim_score.source_extra(
        document, current_present=True, writer_source=writer, source_account=account,
        storage_kind=old_kind,
    )
    return {"document": document, "kind": kind, "region": region, "extra": extra,
            "writer": writer, "account": account}


def store_scores(cur, source_id, document, *, legacy, songs, charts):
    """Insert the projected current rows; returns (written, unmapped, anomalies)."""
    rows, missing, odd = slim_score.project_rows(
        cur, document, legacy=legacy, songs=songs, charts=charts
    )
    if rows:
        execute_values(
            cur,
            "INSERT INTO da2_slim.chart_score(source_id,chart_id,"
            + ",".join(slim_score.METRICS) + ",extra) VALUES %s",
            [(source_id, chart_id, *values, Json(extra_row))
             for chart_id, *values, extra_row in rows],
            page_size=500,
        )
    return len(rows), missing, odd


def current_snapshot_key(revision):
    return f"legacy-observation:{revision}:0"


def register_source(cur, row, prepared, context):
    """Record the source in the work table that scopes the snapshot statements."""
    source_id, partition_key, old_kind, revision, digest = row[:5]
    head = _head_metadata(old_kind, source_id, revision, digest,
                          context["business"], context["recoveries"])
    execute_values(
        cur,
        "INSERT INTO slim_migration_source VALUES %s",
        [(source_id, partition_key, old_kind, revision, digest, current_snapshot_key(revision),
          head["commit_id"], head["sequence"], head["parent"], head["request_hash"],
          prepared["writer"], prepared["account"])],
    )


def suppress_baselines(cur, run):
    # Replicate the old history reader's proven duplicate-baseline rule
    # before loading the new snapshots.  Only head-history candidates
    # carrying the baseline marker are scanned, so this stays a small
    # operation over the old tables instead of detoasting every new
    # snapshot payload.
    cur.execute(
        """
        WITH candidate AS (
          SELECT src.source_id,o.logical_name,hr.files,hr.gaps,
                 (SELECT count(*)
                    FROM score.history_snapshot hs
                   WHERE hs.run_id=%s AND hs.partition_key=src.old_partition
                     AND hs.source_id=src.source_id
                     AND NOT EXISTS (SELECT 1 FROM score.tombstone t
                          WHERE (t.run_id,t.partition_key,t.source_id,t.logical_name)=
                                (hs.run_id,hs.partition_key,hs.source_id,hs.logical_name))
                     AND NOT EXISTS (SELECT 1 FROM score.observation ho
                          WHERE ho.run_id=%s AND ho.partition_key=src.old_partition
                            AND ho.source_id=src.source_id AND ho.revision=src.old_revision
                            AND ho.logical_name LIKE 'history/%%'
                            AND ho.logical_name=hs.logical_name)
                 ) AS old_count
          FROM slim_migration_source src
          JOIN score.history_recovery hr ON hr.run_id=%s
            AND hr.partition_key=src.old_partition AND hr.source_id=src.source_id
          JOIN score.observation o ON o.run_id=%s
            AND o.partition_key=src.old_partition AND o.source_id=src.source_id
            AND o.revision=src.old_revision
            AND o.logical_name LIKE 'history/%%_legacy-baseline_%%'
          JOIN score.raw_record r ON r.run_id=o.run_id
            AND r.partition_key=o.partition_key AND r.source_id=o.source_id
            AND r.digest=o.digest
          WHERE src.old_kind='managed'
            AND hr.matches_current
            AND left(hr.baseline_digest,16) IS NOT NULL
            AND strpos(o.logical_name,
                  '_legacy-baseline_'||left(hr.baseline_digest,16))>0
            AND convert_from(r.original_bytes,'UTF8')::jsonb->'_meta'
                  ->>'baseline_original_sha256'=hr.baseline_digest
        )
        INSERT INTO slim_suppressed_baseline(source_id,logical_name)
        SELECT source_id,logical_name FROM candidate
        WHERE old_count>0 AND old_count=files-gaps
        ON CONFLICT DO NOTHING
        """,
        (run, run, run, run),
    )
    cur.execute("SELECT count(*) FROM slim_suppressed_baseline")
    history_baseline_suppressed = cur.fetchone()[0]
    return history_baseline_suppressed


def insert_observation_snapshots(cur, run, conflict=""):
    # Observation snapshots (current and historical publication states).
    cur.execute(
        """
        INSERT INTO da2_slim.score_snapshot(source_id,snapshot_key,kind,observed_at,payload)
        SELECT src.source_id,
               'legacy-observation:'||o.revision||':'||o.ordinal,
               CASE WHEN o.full_state='full' THEN 'full'
                    WHEN o.full_state='delta' THEN 'delta'
                    WHEN o.data->'_meta'->>'full'='true' THEN 'full'
                    WHEN o.data->'_meta'->>'full'='false' THEN 'delta'
                    ELSE 'unknown' END,
               CASE WHEN o.observed_at ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
                    THEN o.observed_at::timestamptz ELSE NULL END,
               jsonb_build_object(
                 'data',o.data,
                 'origin',jsonb_build_object(
                   'source','legacy','logical_name',o.logical_name,'ordinal',o.ordinal,
                   'revision',o.revision,
                   'commit_id',coalesce(cm.commit_id,src.head_commit_id),
                   'sequence',coalesce(cm.sequence,src.head_sequence),
                   'parent',coalesce(cm.parent,src.head_parent),
                   'request_hash',cm.request_hash,
                   'full_state',o.full_state,'kind',o.full_state,
                   'writer_source',o.writer_source,'source_account',o.source_account,
                   'time_basis',o.time_basis,'observed_at',o.observed_at,
                   'mtime_ns',o.mtime_ns,'ctime_ns',o.ctime_ns,
                   'source_digest',o.digest,'source_bytes',o.source_bytes,
                   'current_present',(o.logical_name='current'),
                   'visible',(o.revision=src.old_revision AND NOT o.deleted
                              AND (src.old_kind='managed' OR o.logical_name='current')
                              AND NOT EXISTS (SELECT 1 FROM slim_suppressed_baseline b
                                   WHERE b.source_id=src.source_id
                                     AND b.logical_name=o.logical_name)),
                   'deleted',o.deleted,'recovered',false,
                   'storage_kind',src.old_kind,
                   'content_sha256',encode(sha256(convert_to(o.data_text,'UTF8')),'hex'),
                   'content_bytes',octet_length(o.data_text)))
        FROM (
          SELECT o.*, octet_length(r.original_bytes) AS source_bytes,
                 decoded.text::jsonb AS data,
                 -- The reference of an object is the digest of what is stored,
                 -- not of the original file (kept as source_digest).
                 (decoded.text::jsonb)::text AS data_text,
                 EXISTS(SELECT 1 FROM score.tombstone t
                        WHERE t.run_id=o.run_id AND t.partition_key=o.partition_key
                          AND t.source_id=o.source_id AND t.logical_name=o.logical_name) AS deleted
          FROM score.observation o
          JOIN score.raw_record r ON r.run_id=o.run_id AND r.partition_key=o.partition_key
            AND r.source_id=o.source_id AND r.digest=o.digest
          CROSS JOIN LATERAL (SELECT convert_from(r.original_bytes,'UTF8') AS text) decoded
          WHERE o.run_id=%s
        ) o
        JOIN slim_migration_source src ON src.source_id=o.source_id
        LEFT JOIN slim_migration_commit cm ON cm.source_id=o.source_id AND cm.commit_id=o.revision
        """ + conflict,
        (run,),
    )


def insert_recovered_snapshots(cur, run, conflict=""):
    # Recovered pre-cutover history is one observation per logical name.
    cur.execute(
        """
        INSERT INTO da2_slim.score_snapshot(source_id,snapshot_key,kind,observed_at,payload)
        SELECT src.source_id,'legacy-history:'||h.logical_name,
               CASE WHEN h.kind='full' THEN 'full'
                    WHEN h.kind='delta' THEN 'delta'
                    WHEN h.data->'_meta'->>'full'='true' THEN 'full'
                    WHEN h.data->'_meta'->>'full'='false' THEN 'delta'
                    ELSE 'unknown' END,
               NULL,
               jsonb_build_object(
                 'data',h.data,
                 'origin',jsonb_build_object(
                   'source','legacy','logical_name',h.logical_name,'ordinal',h.ordinal,
                   'revision',src.old_revision,
                   'commit_id',src.head_commit_id,'sequence',src.head_sequence,
                   'parent',src.head_parent,'kind',h.kind,
                   'writer_source',h.writer_source,'time_basis',h.time_basis,
                   'observed_at',h.observed_at::text,'sort_time',h.sort_time::text,
                   'mtime_ns',h.mtime_ns,'ctime_ns',h.ctime_ns,
                   'source_digest',h.digest,'source_bytes',h.byte_size,
                   'visible',(NOT h.deleted AND hr.source_id IS NOT NULL
                              AND NOT EXISTS (SELECT 1 FROM slim_suppressed_baseline b
                                   WHERE b.source_id=src.source_id
                                     AND b.logical_name=h.logical_name)),
                   'deleted',h.deleted,'recovered',true,
                   'baseline_digest',hr.baseline_digest,
                   'recovery_version',hr.version,
                   'history_recovery',CASE WHEN hr.source_id IS NULL THEN NULL ELSE to_jsonb(hr) END,
                   'content_sha256',encode(sha256(convert_to(h.data_text,'UTF8')),'hex'),
                   'content_bytes',octet_length(h.data_text)))
        FROM (
          SELECT h.*, d.data, d.data::text AS data_text,
                 EXISTS(SELECT 1 FROM score.tombstone t
                        WHERE t.run_id=h.run_id AND t.partition_key=h.partition_key
                          AND t.source_id=h.source_id AND t.logical_name=h.logical_name) AS deleted
          FROM score.history_snapshot h
          CROSS JOIN LATERAL (SELECT h.payload::jsonb AS data) d
          WHERE h.run_id=%s
        ) h
        JOIN slim_migration_source src ON src.source_id=h.source_id
        LEFT JOIN score.history_recovery hr ON hr.run_id=%s
          AND hr.partition_key=src.old_partition AND hr.source_id=src.source_id
        """ + conflict,
        (run, run),
    )


def stamp_current_origin(cur, run):
    # Put baseline/admission provenance on the current observation.
    cur.execute(
        """UPDATE da2_slim.score_snapshot sp
           SET payload=jsonb_set(sp.payload,'{origin,history_recovery}',to_jsonb(hr),true)
           FROM slim_migration_source src, score.history_recovery hr
           WHERE sp.source_id=src.source_id AND sp.snapshot_key=src.current_snapshot_key
             AND hr.run_id=%s AND hr.partition_key=src.old_partition AND hr.source_id=src.source_id""",
        (run,),
    )
    cur.execute(
        """UPDATE da2_slim.score_snapshot sp
           SET payload=jsonb_set(sp.payload,'{origin,native_origin}',to_jsonb(no),true)
           FROM slim_migration_source src, score.native_origin no
           WHERE sp.source_id=src.source_id AND sp.snapshot_key=src.current_snapshot_key
             AND no.run_id=%s AND no.partition_key=src.old_partition AND no.source_id=src.source_id""",
        (run,),
    )


def remap_daily_measurements(cur, run):
    # Daily measurements historically stored the current document digest as
    # their reference.  Re-reference them to the stable snapshot token.
    cur.execute(
        """CREATE TEMP TABLE slim_digest_map ON COMMIT DROP AS
           SELECT DISTINCT ON (o.source_id,o.digest)
                  o.source_id,o.digest AS old_digest,
                  'legacy-observation:'||o.revision||':'||o.ordinal AS snapshot_key
           FROM score.observation o JOIN slim_migration_source src ON src.source_id=o.source_id
           WHERE o.run_id=%s AND o.logical_name='current' AND o.ordinal=0
           ORDER BY o.source_id,o.digest,(o.revision=src.old_revision) DESC,o.revision DESC""",
        (run,),
    )
    cur.execute(
        """WITH updated AS (
             UPDATE score.daily_measurement m
             SET payload=CASE
               WHEN m.payload->>'source'=d.old_digest AND m.payload->'bxx'->>'source'=d.old_digest
                 THEN jsonb_set(jsonb_set(m.payload,'{source}',to_jsonb(d.snapshot_key),true),
                                '{bxx,source}',to_jsonb(d.snapshot_key),true)
               WHEN m.payload->>'source'=d.old_digest
                 THEN jsonb_set(m.payload,'{source}',to_jsonb(d.snapshot_key),true)
               WHEN m.payload->'bxx'->>'source'=d.old_digest
                 THEN jsonb_set(m.payload,'{bxx,source}',to_jsonb(d.snapshot_key),true)
               ELSE m.payload END
             FROM slim_digest_map d
             WHERE m.run_id=%s AND m.source_id=d.source_id
               AND (m.payload->>'source'=d.old_digest OR m.payload->'bxx'->>'source'=d.old_digest)
             RETURNING 1)
           SELECT count(*) FROM updated""",
        (run,),
    )
    daily_updated = cur.fetchone()[0]
    return daily_updated


def migrate(conn, run_id, *, report_path=None, log=None, limit_sources=None):
    run = str(UUID(str(run_id)))
    started = time.monotonic()
    timings = {}
    report = {"run_id": run, "status": "running"}
    count_rows = None
    with conn, conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout=0; SET LOCAL lock_timeout=0")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK,))
        cur.execute(
            """SELECT (SELECT count(*) FROM da2_slim.song)+(SELECT count(*) FROM da2_slim.chart)
               +(SELECT count(*) FROM da2_slim.song_external_id)+(SELECT count(*) FROM da2_slim.score_source)
               +(SELECT count(*) FROM da2_slim.score_snapshot)+(SELECT count(*) FROM da2_slim.chart_score)"""
        )
        if cur.fetchone()[0]:
            raise ValueError("da2_slim target is not empty; refusing a second migration")
        cur.execute("SELECT 1 FROM catalog.release WHERE run_id=%s", (run,))
        if cur.fetchone() is None:
            raise ValueError("source catalog run is absent")
        cur.execute("SELECT 1 FROM score.partition WHERE run_id=%s LIMIT 1", (run,))
        if cur.fetchone() is None:
            raise ValueError("source score run is absent")
        cur.execute("SELECT pg_database_size(current_database())")
        database_before = cur.fetchone()[0]
        old_counts = {}
        for table in ("score.source", "score.observation", "score.history_snapshot",
                      "score.raw_record", "score.material", "score.tombstone",
                      "score.chart_score_compact", "score.field_value_compact",
                      "score.deleted_bundle", "score.deleted_file", "score.source_gap",
                      "score.head", "score.commit_record"):
            if table in ("score.chart_score_compact", "score.field_value_compact",
                         "score.raw_record", "score.material", "score.deleted_bundle",
                         "score.deleted_file", "score.source_gap"):
                cur.execute(f"SELECT count(*) FROM {table}")
            else:
                cur.execute(f"SELECT count(*) FROM {table} WHERE run_id=%s", (run,))
            old_counts[table.split(".", 1)[1]] = cur.fetchone()[0]
        if old_counts.get("deleted_file"):
            raise ValueError(
                "score.deleted_file contains legacy deletion evidence; "
                "resolve source identities before migration"
            )
        timings["verify_source"] = time.monotonic() - started
        phase = time.monotonic()
        songs, raw_songs, constants, ourtaiko_charts, aliases = _catalog_documents(cur, run)
        projected = slim_catalog.project(
            songs, constants=constants, raw_songs=raw_songs,
            ourtaiko_charts=ourtaiko_charts, aliases=aliases,
        )
        fatal = [item for item in projected["conflicts"] if item.get("namespace") != "official"]
        if fatal:
            raise ValueError("catalog identity conflicts: " + json.dumps(fatal[:20], ensure_ascii=False))
        if projected["invalid"]:
            raise ValueError("invalid catalog rows: " + json.dumps(projected["invalid"][:20], ensure_ascii=False))
        slim_catalog.upsert(
            cur, songs, constants=constants, raw_songs=raw_songs,
            ourtaiko_charts=ourtaiko_charts, aliases=aliases,
        )
        core_revision = slim_catalog.core_revision(cur)
        legacy = slim_catalog.legacy_map(cur)
        cur.execute("SELECT id FROM da2_slim.song")
        song_ids = {row[0] for row in cur}
        charts = slim_catalog.chart_lookup(cur)
        timings["catalog"] = time.monotonic() - phase
        phase = time.monotonic()
        context = load_context(cur, run)
        create_work_tables(cur, context["business"])
        kinds = Counter()
        regions = Counter()
        storage_kinds = Counter()
        unmapped = []
        anomalies = []
        invalid_docs = []
        inserted_sources = 0
        inserted_scores = 0
        source_cursor = conn.cursor(name="slim_migration_current")
        source_cursor.itersize = 32
        if limit_sources is not None:
            if limit_sources < 1:
                raise ValueError("limit_sources must be positive")
            source_cursor.execute(current_query() + " LIMIT %s", (run, limit_sources))
        else:
            source_cursor.execute(current_query(), (run,))
        for row in source_cursor:
            source_id = row[0]
            prepared = prepare_source(row, context)
            if "invalid" in prepared:
                invalid_docs.append({"source_id": source_id, "reason": prepared["invalid"]})
                continue
            try:
                execute_values(
                    cur,
                    "INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra) VALUES %s",
                    [(source_id, prepared["kind"], prepared["region"], None, Json(prepared["extra"]))],
                )
            except psycopg2.Error as error:
                invalid_docs.append({"source_id": source_id, "reason": "source_insert_failed",
                                     "detail": error.pgcode})
                continue
            written, missing, odd = store_scores(
                cur, source_id, prepared["document"], legacy=legacy, songs=song_ids, charts=charts
            )
            for item in missing:
                unmapped.append({"source_id": source_id, **item})
            for item in odd:
                anomalies.append({"source_id": source_id, **item})
            inserted_scores += written
            register_source(cur, row, prepared, context)
            kinds[prepared["kind"]] += 1
            regions[prepared["region"]] += 1
            storage_kinds[row[2]] += 1
            inserted_sources += 1
            if log and inserted_sources % 200 == 0:
                log({"phase": "current_sources", "done": inserted_sources})
        source_cursor.close()
        timings["current_sources"] = time.monotonic() - phase
        phase = time.monotonic()
        # Preserve old source identities that have no verified current state.
        # They are exclusion evidence for admission: without this row an old
        # deleted/withheld source ID could be admitted again after the old
        # score registry is removed.
        cur.execute(
            """
            WITH old AS (SELECT DISTINCT source_id,kind FROM score.source),
            current AS (SELECT DISTINCT source_id FROM slim_migration_source),
            absent AS (
              SELECT old.source_id,
                     CASE WHEN bool_or(old.kind='manual') THEN 'manual'
                          WHEN bool_or(old.kind='merged') THEN 'merged'
                          ELSE 'real' END AS kind,
                     jsonb_agg(old.kind ORDER BY old.kind) AS legacy_kinds
              FROM old
              WHERE NOT EXISTS (SELECT 1 FROM current c WHERE c.source_id=old.source_id)
              GROUP BY old.source_id
              UNION ALL
              SELECT db.source_id,'real',jsonb_build_array('deleted_bundle')
              FROM (SELECT DISTINCT source_id FROM score.deleted_bundle
                    WHERE source_id IS NOT NULL) db
              WHERE NOT EXISTS (SELECT 1 FROM current c WHERE c.source_id=db.source_id)
                AND NOT EXISTS (SELECT 1 FROM score.source s WHERE s.source_id=db.source_id)
            )
            SELECT source_id,kind,legacy_kinds FROM absent ORDER BY source_id
            """
        )
        excluded_rows = cur.fetchall()
        if excluded_rows:
            execute_values(
                cur,
                """INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra)
                   VALUES %s ON CONFLICT(id) DO NOTHING""",
                [
                    (source_id, kind, "unknown", None,
                     Json({"current_present": False, "excluded": True,
                           "exclusion_reason": "legacy-source-without-verified-current",
                           "legacy_kinds": legacy_kinds or []}))
                    for source_id, kind, legacy_kinds in excluded_rows
                ],
                page_size=500,
            )
        timings["excluded_sources"] = time.monotonic() - phase
        phase = time.monotonic()
        history_baseline_suppressed = suppress_baselines(cur, run)
        timings["history_baseline_suppression"] = time.monotonic() - phase
        phase = time.monotonic()
        insert_observation_snapshots(cur, run)
        timings["observation_snapshots"] = time.monotonic() - phase
        phase = time.monotonic()
        insert_recovered_snapshots(cur, run)
        timings["recovered_snapshots"] = time.monotonic() - phase
        phase = time.monotonic()
        stamp_current_origin(cur, run)
        cur.execute(
            """UPDATE da2_slim.score_source s SET last_snapshot_key=src.current_snapshot_key
               FROM slim_migration_source src WHERE s.id=src.source_id"""
        )
        timings["current_metadata"] = time.monotonic() - phase
        phase = time.monotonic()
        daily_updated = remap_daily_measurements(cur, run)
        timings["daily_measurement"] = time.monotonic() - phase
        # Explicit consistency summary for the report.
        cur.execute(
            """SELECT (SELECT count(*) FROM da2_slim.song),
                      (SELECT count(*) FROM da2_slim.chart),
                      (SELECT count(*) FROM da2_slim.song_external_id),
                      (SELECT count(*) FROM da2_slim.score_source),
                      (SELECT count(*) FROM da2_slim.score_snapshot),
                      (SELECT count(*) FROM da2_slim.chart_score)"""
        )
        totals = cur.fetchone()
        cur.execute(
            """SELECT count(*) FILTER (WHERE payload->'origin'->>'recovered'='true'),
                      count(*) FILTER (WHERE payload->'origin'->>'recovered'<>'true'),
                      count(*) FILTER (WHERE payload->'origin'->>'deleted'='true')
               FROM da2_slim.score_snapshot"""
        )
        snapshot_totals = cur.fetchone()
        report.update(
            {
                "status": "committed",
                "source_database_bytes_before": database_before,
                "old_counts": old_counts,
                "catalog": {
                    "songs": totals[0], "charts": totals[1], "external_ids": totals[2],
                    "core_revision": core_revision,
                    "official_conflicts": [item for item in projected["conflicts"]
                                           if item.get("namespace") == "official"],
                },
                "sources": {
                    "count": totals[3], "kinds": dict(kinds), "regions": dict(regions),
                    "storage_kinds": dict(storage_kinds),
                    "current": inserted_sources,
                    "excluded": len(excluded_rows),
                    "excluded_source_ids": [row[0] for row in excluded_rows[:500]],
                },
                "scores": {"chart_rows": totals[5]},
                "snapshots": {
                    "total": totals[4], "recovered": snapshot_totals[0],
                    "observations": snapshot_totals[1], "deleted_markers": snapshot_totals[2],
                },
                "current_sources_processed": inserted_sources,
                "unmapped_count": len(unmapped),
                "unmapped": unmapped[:500],
                "anomaly_count": len(anomalies),
                "anomalies": anomalies[:200],
                "invalid_documents": invalid_docs[:100],
                "daily_measurement_updated": daily_updated,
                "history_baseline_suppressed": history_baseline_suppressed,
                "partial_qa_limit_sources": limit_sources,
                "timings_seconds": timings,
            }
        )
        report["status"] = "committed"
        report["elapsed_seconds"] = time.monotonic() - started
    # Compute sizes and planner statistics after the commit.
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            for table in ("song", "chart", "song_external_id", "score_source",
                          "score_snapshot", "chart_score"):
                cur.execute(f"ANALYZE da2_slim.{table}")
            cur.execute(
                """SELECT pg_size_pretty(pg_total_relation_size('da2_slim.song')),
                          pg_size_pretty(pg_total_relation_size('da2_slim.chart')),
                          pg_size_pretty(pg_total_relation_size('da2_slim.song_external_id')),
                          pg_size_pretty(pg_total_relation_size('da2_slim.score_source')),
                          pg_size_pretty(pg_total_relation_size('da2_slim.score_snapshot')),
                          pg_size_pretty(pg_total_relation_size('da2_slim.chart_score')),
                          pg_size_pretty(pg_database_size(current_database()))"""
            )
            report["sizes"] = list(cur.fetchone())
            report["sizes"] = {
                "song": report["sizes"][0], "chart": report["sizes"][1],
                "song_external_id": report["sizes"][2], "score_source": report["sizes"][3],
                "score_snapshot": report["sizes"][4], "chart_score": report["sizes"][5],
                "database": report["sizes"][6],
            }
    finally:
        conn.autocommit = False
    if report_path is not None:
        _write_report(Path(report_path), report)
    return report


def _write_report(path, report):
    path = path.absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + ".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True, help="libpq service name for the target database")
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--install", action="store_true", help="create the empty da2_slim schema first")
    parser.add_argument("--qa-limit-sources", type=int,
                        help="DISPOSABLE QA ONLY: migrate only the first N current sources for a smoke test")
    args = parser.parse_args()
    conn = psycopg2.connect(service=args.service, application_name="da2-slim-migrate",
                            connect_timeout=10)
    try:
        if args.install:
            _install_or_check(conn)
        report = migrate(conn, str(args.run_id), report_path=args.report,
                         limit_sources=args.qa_limit_sources,
                         log=lambda item: print(json.dumps(item, sort_keys=True), file=sys.stderr, flush=True))
    finally:
        conn.close()
    print(json.dumps({
        "status": report["status"], "songs": report["catalog"]["songs"],
        "charts": report["catalog"]["charts"], "sources": report["sources"]["count"],
        "snapshots": report["snapshots"]["total"], "chart_score": report["scores"]["chart_rows"],
        "unmapped": report["unmapped_count"], "elapsed_seconds": report["elapsed_seconds"],
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
