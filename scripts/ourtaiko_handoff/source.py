"""Read committed current and history from PostgreSQL, never legacy files."""
import hashlib
from da2.score_repo import ScoreRepository


def catalog(cursor, run):
    cursor.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
    row = cursor.fetchone()
    if not row:
        raise ValueError('catalog run is absent')
    revision = row[0]
    cursor.execute("""SELECT d.digest,d.row_count,i.ordinal,i.attributes
        FROM catalog.dataset d JOIN catalog.item i USING(run_id,name)
        WHERE d.run_id=%s AND d.name='song_data.json' ORDER BY i.ordinal""", (run,))
    rows = cursor.fetchall()
    if not rows or len(rows) != rows[0][1] or any(r[2] != i for i, r in enumerate(rows)):
        raise ValueError('incomplete catalog projection')
    return revision, rows[0][0], [r[3] for r in rows]


def snapshots(cursor, doc, include_history):
    scope = doc.run_id, doc.partition_key, doc.source_id
    cursor.execute("""SELECT time_basis,observed_at FROM score.observation WHERE
        (run_id,partition_key,source_id,revision,logical_name)=(%s,%s,%s,%s,'current')""",
        (*scope, doc.revision))
    basis, observed = cursor.fetchone()
    payload = ScoreRepository.load_current(cursor, doc)
    yield ('current', 'current', doc.revision, doc.digest, doc.full_state, basis, observed,
           doc.mtime_ns, doc.ctime_ns, payload, {'origin':doc.kind, 'ordinal':0, 'sort_time':None})
    if not include_history:
        return
    # Match the active head. Previous commit observations must not leak into this view.
    cursor.execute("""SELECT o.logical_name,o.digest,o.full_state,o.time_basis,o.observed_at,
        o.mtime_ns,o.ctime_ns,o.ordinal FROM score.observation o
        WHERE (o.run_id,o.partition_key,o.source_id,o.revision)=(%s,%s,%s,%s)
        AND o.logical_name LIKE 'history/%%' AND NOT EXISTS (
            SELECT FROM score.tombstone t WHERE
            (t.run_id,t.partition_key,t.source_id,t.commit_id,t.logical_name)=
            (o.run_id,o.partition_key,o.source_id,o.revision,o.logical_name))
        ORDER BY o.ordinal""", (*scope, doc.revision))
    native = cursor.fetchall()
    names = {r[0] for r in native}
    for name, digest, state, basis, observed, mt, ct, ordinal in native:
        payload = ScoreRepository.document(cursor, *scope, digest)
        yield name, 'history', doc.revision, digest, state, basis, observed, mt, ct, payload, {'origin':'native', 'ordinal':ordinal, 'sort_time':None}
    # The recovered pre-cutover history belongs only to its admitted baseline.
    cursor.execute("""SELECT h.logical_name,h.digest,h.kind,h.time_basis,h.observed_at,
        h.mtime_ns,h.ctime_ns,h.payload::text,h.byte_size,r.version,h.ordinal,h.sort_time
        FROM score.history_snapshot h JOIN score.history_recovery r
          USING(run_id,partition_key,source_id)
        LEFT JOIN score.native_origin n USING(run_id,partition_key,source_id)
        LEFT JOIN score.current_seal seal USING(run_id,partition_key,source_id)
        WHERE (h.run_id,h.partition_key,h.source_id)=(%s,%s,%s)
        AND r.baseline_digest=COALESCE(n.baseline_digest,seal.digest)
        AND NOT EXISTS (SELECT FROM score.tombstone t WHERE
            (t.run_id,t.partition_key,t.source_id,t.logical_name)=
            (h.run_id,h.partition_key,h.source_id,h.logical_name))
        ORDER BY h.ordinal""", scope)
    # Fetch references before yielding; callers execute SQL using this same cursor.
    recovered = cursor.fetchall()
    import json
    for name, digest, state, basis, observed, mt, ct, raw, size, revision, ordinal, sort_time in recovered:
        if name in names:
            continue
        encoded = raw.encode('utf-8')
        if len(encoded) != size or hashlib.sha256(encoded).hexdigest() != digest:
            raise ValueError('recovered history checksum mismatch')
        yield name, 'history', revision, digest, state, basis, str(observed) if observed else None, mt, ct, json.loads(raw), {'origin':'recovered', 'ordinal':ordinal, 'sort_time':str(sort_time) if sort_time else None}
