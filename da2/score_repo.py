"""Read committed facts only. Migration and playback never trigger awards or sync."""

import re
from collections import defaultdict
from hashlib import sha256
from typing import TYPE_CHECKING, NamedTuple

from .db import transaction
from .score import COLUMNS, restore_document, score_rows

if TYPE_CHECKING:
    from .snapshot import Snapshot


def import_source(engine, snapshot: "Snapshot"):
    rows = score_rows(snapshot)
    key = "score/" + sha256(snapshot.sid.encode()).hexdigest()
    return engine.load(key, rows, [(issue, ref) for _, issue, ref, _ in rows["source_gap"]])


def import_deleted(engine, bundle, files):
    match = re.fullmatch(r"([\w-]+)-([a-f0-9]{32})", bundle)
    source, backup = match.groups() if match else (None, None)
    rows = {
        "deleted_bundle": [(bundle, source, backup, "backup" if match else "unclassified")],
        "deleted_file": [(bundle, k, f.digest, f.raw, f.mtime, f.ctime) for k, f in files.items()],
    }
    return engine.load("deleted/" + sha256(bundle.encode()).hexdigest(), rows, [("deletion_review", bundle)])


def documents(charts, fields):
    chart_groups = defaultdict(list)
    field_groups = defaultdict(list)
    for row in charts:
        chart_groups[row[1]].append(row)
    for row in fields:
        field_groups[row[1]].append(row)
    return {key: restore_document(chart_groups[key], parts) for key, parts in field_groups.items()}


class CurrentDocument(NamedTuple):
    run_id: str
    source_id: str
    partition_key: str
    kind: str
    revision: str
    digest: str
    mtime_ns: int
    ctime_ns: int
    full_state: str
    writer_source: str | None
    source_account: str | None
    document_id: int


# active_seal already hides the preserved baseline after native admission.
# Use exactly the same source, observation and document keys for point and group reads.
CURRENT_DOCUMENTS = """
 SELECT s.run_id, s.source_id, s.partition_key, s.kind, o.revision, o.digest, o.mtime_ns, o.ctime_ns,
        o.full_state, o.writer_source, o.source_account, d.document_id
 FROM score.source s
 JOIN score.partition p USING (run_id,partition_key)
 LEFT JOIN score.head h USING (run_id,partition_key,source_id)
 LEFT JOIN score.current_seal seal USING (run_id,partition_key,source_id)
 JOIN score.observation o USING (run_id,partition_key,source_id)
 LEFT JOIN score.document_key d ON (d.run_id,d.partition_key,d.source_id,d.digest)=
                                    (s.run_id,s.partition_key,s.source_id,o.digest)
 WHERE s.run_id=%s AND p.status='verified' AND s.current_present
 AND o.ordinal=0 AND o.logical_name='current'
 AND ((s.kind='managed' AND h.commit_id=o.revision AND seal.digest IS NULL)
   OR (s.kind='current_only' AND h.commit_id IS NULL
       AND (seal.revision,seal.digest)=(o.revision,o.digest)))
 AND NOT EXISTS (SELECT FROM score.tombstone t WHERE
    (t.run_id,t.partition_key,t.source_id,t.commit_id,t.logical_name)=
    (s.run_id,s.partition_key,s.source_id,o.revision,'current'))
"""
_CHART_COLUMNS = ",".join(COLUMNS["chart_score"][2:])
_FIELD_COLUMNS = ",".join(COLUMNS["field_value"][2:])


class ScoreRepository:
    def __init__(self, conn, run):
        self.conn = conn
        self.run = run

    @staticmethod
    def current_documents(cursor, run, sources=None):
        """Select current documents in one caller-owned, repeatable-read snapshot."""
        query, args = CURRENT_DOCUMENTS, [run]
        if sources is not None:
            sources = list(dict.fromkeys(sources))
            if not sources:
                return {}
            query += " AND s.source_id=ANY(%s) AND s.partition_key=ANY(%s)"
            args += [sources, ["score/" + sha256(s.encode()).hexdigest() for s in sources]]
        cursor.execute(query, args)
        result = {}
        for row in cursor:
            doc = CurrentDocument(*row)
            if doc.source_id in result:
                raise ValueError("ambiguous current score")
            if doc.partition_key != "score/" + sha256(doc.source_id.encode()).hexdigest():
                raise ValueError("unexpected current score partition")
            if doc.document_id is None:
                raise ValueError("missing current score document")
            result[doc.source_id] = doc
        return result

    @staticmethod
    def current_reference(cursor, run, key, source_id):
        doc = ScoreRepository.current_documents(cursor, run, [source_id]).get(source_id)
        if doc and doc.partition_key == key:
            return doc.kind, doc.revision, doc.digest, doc.mtime_ns, doc.ctime_ns
        return None

    @staticmethod
    def load_current(cursor, doc, *, song_ids=None, songs_only=False):
        """Read chart columns and their extension fields. Never infer a missing baseline."""
        if doc.full_state not in ("full", "implicit_full"):
            # Older upstreams also wrote complete currents without the full flag.
            # Reassemble and check the entire typed document before taking a subset.
            payload = ScoreRepository.document(cursor, doc.run_id, doc.partition_key,
                                               doc.source_id, doc.digest)
            meta = payload.get("_meta") or {}
            if (doc.full_state == "delta" or not isinstance(meta, dict) or meta.get("full") is False
                    or payload.get("songs_removed") or not isinstance(payload.get("songs"), list)):
                raise ValueError("current score is not a full document")
            if song_ids is not None:
                payload["songs"] = [row for row in payload["songs"] if str(row.get("song_no")).lstrip("0") in song_ids]
            return {"songs": payload["songs"]} if songs_only else payload

        charts = f"SELECT {_CHART_COLUMNS} FROM score.chart_score_compact WHERE document_id=%s"
        fields = f"SELECT {_FIELD_COLUMNS} FROM score.field_value_compact WHERE document_id=%s"
        args = [doc.document_id]
        if song_ids is not None:
            charts += " AND (ltrim(song_no,'0')=ANY(%s) OR operation<>'upsert' OR song_no IS NULL OR level IS NULL)"
            args.append(list(song_ids))
        cursor.execute(charts, args)
        rows = [(doc.source_id, doc.digest, *row) for row in cursor]
        if any(r[3] != "upsert" for r in rows):
            raise ValueError("unexpected current chart removal")
        args = [doc.document_id]
        if songs_only:
            fields += " AND (path IN ('','/songs','/songs_removed') OR path LIKE '/songs/%%')"
        if song_ids is not None:
            fields += " AND (path NOT LIKE '/songs/%%' OR split_part(path,'/',3)=ANY(%s))"
            args.append([str(row[2]) for row in rows])
        cursor.execute(fields, args)
        payload = restore_document(rows, ((doc.source_id, doc.digest, *row) for row in cursor))
        if payload.get("songs_removed") or not isinstance(payload.get("songs"), list):
            raise ValueError("incomplete current score")
        if song_ids is not None:
            payload["songs"] = [row for row in payload["songs"] if row is not None]
        return payload

    @staticmethod
    def current_for_profile(cursor, run, source, *, title_only=False, song_no=None, aliases=None):
        """The caller chooses one real, manual or already materialized virtual source."""
        doc = ScoreRepository.current_documents(cursor, run, [source]).get(source)
        if doc is None:
            cursor.execute("""SELECT FROM score.source WHERE run_id=%s AND source_id=%s
                              AND current_present AND kind IN ('current_only','managed')""", (run, source))
            if cursor.fetchone() is not None:
                raise ValueError("unverified current score")
            return {"found": False}
        if title_only:
            cursor.execute(f"""SELECT {_FIELD_COLUMNS} FROM score.field_value_compact
                    WHERE document_id=%s AND path IN ('','/profile','/profile/gameCostume',
                    '/profile/gameCostume/title')""", (doc.document_id,))
            payload = restore_document([], ((source, doc.digest, *row) for row in cursor))
            profile = payload.get("profile") or {}
            return {"found": True, "title": (profile.get("gameCostume") or {}).get("title") or ""}
        from taiko_bot.catalog_identity import canonical_song_id, normalize_score_payload

        aliases = aliases or {}
        keys = None
        if song_no is not None:
            song_no = canonical_song_id(song_no, aliases)
            keys = {str(song_no)} | {str(old) for old, current in aliases.items() if current == song_no}
        scores = ScoreRepository.load_current(cursor, doc, song_ids=keys, songs_only=True)
        rows = normalize_score_payload(scores, aliases)["songs"]
        return {"found": True, "songs": rows, "songNo": song_no}

    def current(self, source_id):
        with transaction(self.conn, "score") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(self.run),))
            doc = self.current_documents(cur, self.run, [source_id]).get(source_id)
            return self.load_current(cur, doc) if doc else None

    @staticmethod
    def document(cursor, run, key, source_id, digest):
        """Read one live or historical document under the caller's source lease."""

        def read(table):
            cursor.execute(
                f"""SELECT * FROM score.{table}
                    WHERE (run_id,partition_key,source_id,digest)=(%s,%s,%s,%s)""",
                (run, key, source_id, digest),
            )
            return [row[2:] for row in cursor]

        return restore_document(read("chart_score"), read("field_value"))

    def view(self, source_id: str) -> list[tuple[str, dict]]:
        with transaction(self.conn, "score") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(self.run),))
            cur.execute(
                """SELECT logical_name,digest FROM score.visible_document
                        WHERE run_id=%s AND source_id=%s ORDER BY ordinal""",
                (self.run, source_id),
            )
            entries = list(cur)

            def read(view):
                cur.execute(
                    f"SELECT * FROM score.visible_{view} WHERE run_id=%s AND source_id=%s",
                    (self.run, source_id),
                )
                return [r[2:] for r in cur]

            decoded = documents(read("chart"), read("field"))
            return [(name, decoded[digest]) for name, digest in entries]
