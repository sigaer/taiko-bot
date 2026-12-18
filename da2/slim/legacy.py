"""The old model's valid-current rule, independent of the connection role.

The old runtime read ``score.current_seal`` as ``da2_score_app``.  For that
role the restrictive ``active_seal`` policy hides a preserved seal once a
native admission recorded it as ``score.native_origin.baseline_digest``; the
source is then ``managed`` and its verified head is the current document.

Migration, validation and repair run on an administrative connection that
the policy does not apply to.  Reusing the runtime predicate there sees the
superseded seal, so ``seal.digest IS NULL`` is false and a readable source
is classified as having no current at all.  Everything in ``da2.slim`` that
needs "what the old runtime served" must use this module instead, which
states the policy in the query itself.
"""

from __future__ import annotations

from hashlib import sha256

# Same visibility as the ``active_seal`` policy in
# maintenance/da2/production/wahlap.sql, expressed as a join condition.
ACTIVE_SEAL_JOIN = """
 LEFT JOIN score.current_seal seal ON seal.run_id=s.run_id
   AND seal.partition_key=s.partition_key AND seal.source_id=s.source_id
   AND NOT EXISTS (SELECT 1 FROM score.native_origin n
        WHERE n.run_id=seal.run_id AND n.partition_key=seal.partition_key
          AND n.source_id=seal.source_id AND n.baseline_digest=seal.digest)
"""

# Requires the aliases s (score.source), p (score.partition), h (score.head),
# seal (ACTIVE_SEAL_JOIN) and o (score.observation).
CURRENT_RULE = """
 p.status='verified' AND s.current_present
 AND o.ordinal=0 AND o.logical_name='current'
 AND ((s.kind='managed' AND h.commit_id=o.revision AND seal.digest IS NULL)
   OR (s.kind='current_only' AND h.commit_id IS NULL
       AND (seal.revision,seal.digest)=(o.revision,o.digest)))
 AND NOT EXISTS (SELECT 1 FROM score.tombstone t WHERE
   (t.run_id,t.partition_key,t.source_id,t.commit_id,t.logical_name)=
   (s.run_id,s.partition_key,s.source_id,o.revision,'current'))
"""

_SOURCES = """
 FROM score.source s
 JOIN score.partition p ON p.run_id=s.run_id AND p.partition_key=s.partition_key
 LEFT JOIN score.head h ON h.run_id=s.run_id AND h.partition_key=s.partition_key
   AND h.source_id=s.source_id
""" + ACTIVE_SEAL_JOIN + """
 JOIN score.observation o ON o.run_id=s.run_id AND o.partition_key=s.partition_key
   AND o.source_id=s.source_id
"""

CURRENT_DOCUMENTS = (
    """
 SELECT s.run_id,s.source_id,s.partition_key,s.kind,o.revision,o.digest,o.mtime_ns,o.ctime_ns,
        o.full_state,o.writer_source,o.source_account,d.document_id
"""
    + _SOURCES
    + """
 LEFT JOIN score.document_key d ON (d.run_id,d.partition_key,d.source_id,d.digest)=
                                    (s.run_id,s.partition_key,s.source_id,o.digest)
 WHERE s.run_id=%s AND
"""
    + CURRENT_RULE
)

# Identity and revision only: no document join, no original bytes.
CURRENT_REVISIONS = (
    " SELECT s.source_id,s.kind,o.revision" + _SOURCES + " WHERE s.run_id=%s AND " + CURRENT_RULE
)

# A source whose preserved seal was superseded by a native publication: the
# exact set the unqualified predicate drops on an administrative connection.
SUPERSEDED_SEAL = """
 SELECT s.source_id
 FROM score.source s
 JOIN score.current_seal c ON c.run_id=s.run_id AND c.partition_key=s.partition_key
   AND c.source_id=s.source_id
 JOIN score.native_origin n ON n.run_id=c.run_id AND n.partition_key=c.partition_key
   AND n.source_id=c.source_id AND n.baseline_digest=c.digest
 WHERE s.run_id=%s
"""


def partition_key(source_id):
    return "score/" + sha256(source_id.encode()).hexdigest()


def current_documents(cursor, run, sources=None):
    """Old current documents as the runtime role saw them.

    Returns the same ``CurrentDocument`` tuples as
    ``ScoreRepository.current_documents`` so the old loaders keep working.
    """
    from da2.score_repo import CurrentDocument

    query, args = CURRENT_DOCUMENTS, [run]
    if sources is not None:
        sources = list(dict.fromkeys(sources))
        if not sources:
            return {}
        query += " AND s.source_id=ANY(%s) AND s.partition_key=ANY(%s)"
        args += [sources, [partition_key(source) for source in sources]]
    cursor.execute(query, args)
    result = {}
    for row in cursor:
        doc = CurrentDocument(*row)
        if doc.source_id in result:
            raise ValueError("ambiguous current score")
        if doc.partition_key != partition_key(doc.source_id):
            raise ValueError("unexpected current score partition")
        if doc.document_id is None:
            raise ValueError("missing current score document")
        result[doc.source_id] = doc
    return result


def superseded_seal_sources(cursor, run):
    cursor.execute(SUPERSEDED_SEAL, (run,))
    return {row[0] for row in cursor}
