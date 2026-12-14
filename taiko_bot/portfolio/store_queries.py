"""Static SQL projections at the recommendation service's storage boundary."""
import json


def ready(db, name):
    if getattr(db, 'postgres', False):
        # The migration owner installs the schema. A missing PG relation must
        # raise, never appear to be a legacy database without a table.
        return True
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def has_growth(db):
    return getattr(db, 'postgres', False) or 'growth' in {
        row[1] for row in db.execute('PRAGMA table_info(bot_sheet_delivery)')}


def choices(db, batch, action_ids):
    if getattr(db, 'postgres', False):
        return db.execute("""
            SELECT candidate.value FROM batches b,
                   LATERAL jsonb_array_elements(b.material->'candidatePool') AS candidate(value)
            WHERE b.id=? AND candidate.value->>'actionId'=ANY(?::text[])
        """, (batch, list(action_ids)))
    return db.execute("""
        SELECT candidate.value FROM batches, json_each(material,'$.candidatePool') candidate
        WHERE batches.id=? AND json_extract(candidate.value,'$.actionId') IN (SELECT value FROM json_each(?))
    """, (batch, json.dumps(list(action_ids))))


def display(db):
    if getattr(db, 'postgres', False):
        return db.execute("""
            SELECT id,snapshot,sequence,fingerprint,material->>'catalogRevision' AS revision,
                   state->'displayIds' AS ids,
                   (jsonb_typeof(state->'assignedIds')='array'
                    AND jsonb_typeof(state->'invalidated')='array'
                    AND (state->'assignedIds') @> (state->'displayIds')
                    AND NOT EXISTS (
                        SELECT FROM jsonb_array_elements(state->'displayIds') shown(value)
                        WHERE state->'invalidated' @> jsonb_build_array(shown.value)
                    )) AS assigned
            FROM batches ORDER BY rowid DESC LIMIT 1
        """).fetchone()
    return db.execute("""
        SELECT id, snapshot, sequence, fingerprint,
               json_extract(material,'$.catalogRevision') AS revision,
               json_extract(state,'$.displayIds') AS ids,
               (json_type(state,'$.assignedIds')='array'
                AND json_type(state,'$.invalidated')='array'
                AND NOT EXISTS (
                    SELECT 1 FROM json_each(state,'$.displayIds') AS shown
                    WHERE NOT EXISTS (SELECT 1 FROM json_each(state,'$.assignedIds') AS assigned
                                      WHERE assigned.value=shown.value)
                       OR EXISTS (SELECT 1 FROM json_each(state,'$.invalidated') AS removed
                                  WHERE removed.value=shown.value)
                )) AS assigned
        FROM batches ORDER BY rowid DESC LIMIT 1
    """).fetchone()


def assignments(db, ids):
    if getattr(db, 'postgres', False):
        return db.execute("""
            SELECT id,snapshot,sequence,fingerprint,material->>'catalogRevision',
                   state->'assignedIds',state->'invalidated'
            FROM batches WHERE id=ANY(?::text[])
              AND jsonb_typeof(state->'assignedIds')='array'
              AND jsonb_typeof(state->'invalidated')='array'
              AND jsonb_typeof(state->'displayIds')='array'
        """, (ids,))
    return db.execute("""
        SELECT id,snapshot,sequence,fingerprint,json_extract(material,'$.catalogRevision'),
               json_extract(state,'$.assignedIds'),json_extract(state,'$.invalidated')
        FROM batches WHERE id IN (SELECT value FROM json_each(?))
          AND json_type(state,'$.assignedIds')='array'
          AND json_type(state,'$.invalidated')='array'
          AND json_type(state,'$.displayIds')='array'
    """, (json.dumps(ids),))


def timestamp(db):
    if getattr(db, 'postgres', False):
        return "body->>'timestamp'"
    return "json_extract(body,'$.timestamp')"
