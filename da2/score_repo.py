"""Read committed facts only. Migration and playback never trigger awards or sync."""

import re
from collections import defaultdict
from hashlib import sha256

from .db import transaction
from .score import restore_document, score_rows
from .snapshot import Snapshot


def import_source(engine, snapshot: Snapshot):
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


class ScoreRepository:
    def __init__(self, conn, run):
        self.conn = conn
        self.run = run

    @staticmethod
    def current_reference(cursor, run, key, source_id):
        """The sole ordinal-zero observation, never a historical substitute."""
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

    def current(self, source_id):
        with transaction(self.conn, "score") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(self.run),))
            scope = (self.run, "score/" + sha256(source_id.encode()).hexdigest(), source_id)
            ref = self.current_reference(cur, *scope)
            if not ref or ref[0] not in ("current_only", "managed"):
                return None
            if ref[0] == "current_only":
                cur.execute(
                    """SELECT 1 FROM score.current_seal WHERE
                    (run_id,partition_key,source_id,revision,digest)=(%s,%s,%s,%s,%s)""",
                    (*scope, ref[1], ref[2]),
                )
                if not cur.fetchone():
                    raise ValueError("invalid current seal")
            return self.document(cur, *scope, ref[2])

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
