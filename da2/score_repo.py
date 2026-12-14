"""Read committed facts only. Migration and playback never trigger awards or sync."""

from collections import defaultdict
from hashlib import sha256
import re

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
