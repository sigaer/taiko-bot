"""One atomic COPY/checkpoint per partition. Versions are immutable rehearsal datasets."""

import datetime as dt
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import re
import uuid

import psycopg2
import orjson

from .db import check_domain, transaction


def scalar(value):
    if isinstance(value, (bytes, memoryview)):
        return "b", bytes(value)
    if value is None:
        return "n", b""
    if isinstance(value, bool):
        return "t", b"t" if value else b"f"
    if isinstance(value, (int, Decimal)):
        return "i", str(value).encode()
    if isinstance(value, float):
        return "f", repr(value).encode()
    if isinstance(value, dt.datetime):
        return "d", value.isoformat().encode()
    if isinstance(value, dt.date):
        return "D", value.isoformat().encode()
    if isinstance(value, str):
        return "s", value.encode()
    raise TypeError("unsupported scalar")


def fingerprint(rows):
    h = sha256()
    count = 0
    for table in sorted(rows):
        h.update(table.encode() + b"\0")
        hashes = []
        for row in rows[table]:
            if table in ("chart_score", "field_value"):
                hashes.append(sha256(orjson.dumps(row)).digest())
                continue
            item = sha256()
            for value in row:
                tag, data = scalar(value)
                item.update(tag.encode() + len(data).to_bytes(8, "big"))
                item.update(data)
            hashes.append(item.digest())
        count += len(hashes)
        h.update(len(hashes).to_bytes(8, "big"))
        for digest in sorted(hashes):
            h.update(digest)
    return count, h.hexdigest()


def encoded(value):
    if value is None:
        return r"\N"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return value.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")
    tag, b = scalar(value)
    if tag == "n":
        return r"\N"
    s = r"\x" + b.hex() if tag == "b" else b.decode()
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")


def copy_rows(cur, target, prefix, rows):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", target):
        raise ValueError("invalid COPY target")
    cur.execute("SELECT row_security_active(%s::regclass)", (target,))
    compact = target in ("score.chart_score", "score.field_value")
    staged = cur.fetchone()[0] or compact
    dest = target
    if staged:
        # COPY cannot apply row policies. INSERT enforces them after the bulk load.
        dest = "pg_temp.stage_" + uuid.uuid4().hex
        cur.execute(f"CREATE TEMP TABLE {dest} (LIKE {target}) ON COMMIT DROP")
    buf = StringIO()
    start = "\t".join(map(encoded, prefix)) + "\t"
    for row in rows:
        buf.write(start + "\t".join(map(encoded, row)) + "\n")
        if buf.tell() >= 2**20:
            buf.seek(0)
            cur.copy_expert(f"COPY {dest} FROM STDIN", buf)
            buf = StringIO()
    if buf.tell():
        buf.seek(0)
        cur.copy_expert(f"COPY {dest} FROM STDIN", buf)
    if staged:
        if compact:
            from .score import COLUMNS

            # Missing mappings must fail the batch, never disappear in an inner join.
            fields = ",".join("s." + col for col in COLUMNS[target.split(".")[1]][2:])
            cur.execute(f"""INSERT INTO {target}_compact SELECT {fields},d.document_id
                FROM {dest} s LEFT JOIN score.document_key d USING(run_id,partition_key,source_id,digest)""")
        else:
            cur.execute(f"INSERT INTO {target} SELECT * FROM {dest}")
        cur.execute(f"DROP TABLE {dest}")


class Engine:
    def __init__(self, conn, domain, system, snapshot, mapping, *, resume_input=False):
        check_domain(domain)
        self.conn, self.domain = conn, domain
        if not all((system, snapshot, mapping)):
            raise ValueError("snapshot metadata required")
        with transaction(conn, domain, "loader") as cur:
            cur.execute(f"SELECT max(version) FROM {domain}.schema_history")
            version = cur.fetchone()[0]
            if resume_input:
                if system not in ('viewer-core','viewer-extension','viewer-native','viewer-vault'):
                    raise ValueError("unexpected immutable input")
                cur.execute(f"""SELECT schema_version FROM {domain}.migration_run
                    WHERE (source_system,source_snapshot,mapping_version)=(%s,%s,%s)""",
                    (system,snapshot,mapping))
                prior = cur.fetchall()
                if len(prior) > 1:
                    raise ValueError("ambiguous migration version")
                if prior:
                    version = prior[0][0]
            meta = (system, snapshot, mapping, version)
            cur.execute(
                f"INSERT INTO {domain}.migration_run VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (str(uuid.uuid4()), *meta),
            )
            cur.execute(
                f"""SELECT run_id FROM {domain}.migration_run WHERE
                        (source_system,source_snapshot,mapping_version,schema_version)=(%s,%s,%s,%s)""",
                meta,
            )
            self.run = cur.fetchone()[0]
            cur.execute(
                """SELECT table_name FROM information_schema.columns
                         WHERE table_schema=%s AND column_name='partition_key' AND ordinal_position=2""",
                (domain,),
            )
            self.tables = {r[0] for r in cur} - {"partition", "difference"}

    def export(self, cur, key, tables):
        if not set(tables) <= self.tables:
            raise ValueError("table outside domain")
        for table in sorted(tables):
            cur.execute(
                f"SELECT * FROM {self.domain}.{table} WHERE run_id=%s AND partition_key=%s", (self.run, key)
            )
            yield table, [tuple(bytes(v) if isinstance(v, memoryview) else v for v in row[2:]) for row in cur]

    def _readback(self, cur, key, rows):
        # A large source can contain hundreds of MB. Never buffer the entire
        # PostgreSQL result in libpq alongside the material being verified.
        def read(table):
            with cur.connection.cursor(name="da2_readback") as stream:
                stream.itersize = 16 if table in ("raw_record", "deleted_file", "export_line") else 2048
                stream.execute(
                    f"SELECT * FROM {self.domain}.{table} WHERE run_id=%s AND partition_key=%s",
                    (self.run, key),
                )
                for row in stream:
                    yield row[2:]

        return fingerprint({table: read(table) for table in rows})

    def _difference(self, cur, key, issue, digest, status):
        d = self.domain
        cur.execute(
            f"INSERT INTO {d}.difference VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (self.run, key, issue, digest),
        )
        cur.execute(
            f"""UPDATE {d}.partition SET status=%s,updated_at=now(),
                    difference_count=(SELECT count(*) FROM {d}.difference WHERE run_id=%s AND partition_key=%s)
                    WHERE run_id=%s AND partition_key=%s""",
            (status, self.run, key, self.run, key),
        )
        return status

    def block(self, key, issue):
        d = self.domain
        with transaction(self.conn, d, "loader") as cur:
            cur.execute(
                f"""INSERT INTO {d}.partition(run_id,partition_key,expected_count,expected_hash,status)
                         VALUES (%s,%s,0,'unavailable','failed') ON CONFLICT DO NOTHING""",
                (self.run, key),
            )
            cur.execute(
                f"SELECT actual_hash FROM {d}.partition WHERE run_id=%s AND partition_key=%s FOR UPDATE",
                (self.run, key),
            )
            status = "quarantined" if cur.fetchone()[0] else "failed"
            return self._difference(cur, key, issue, "unavailable", status)

    def load(self, key, rows, issues=()):
        d = self.domain
        if (
            not key
            or not rows
            or not set(rows) <= self.tables
            or not all(re.fullmatch("[a-z_0-9]+", t) for t in rows)
        ):
            raise ValueError("invalid partition or tables")
        expected = fingerprint(rows)
        prefix = (self.run, key)
        with transaction(self.conn, d, "loader") as cur:
            cur.execute(
                f"""INSERT INTO {d}.partition(run_id,partition_key,expected_count,expected_hash,status)
                         VALUES (%s,%s,%s,%s,'loading') ON CONFLICT DO NOTHING""",
                (*prefix, *expected),
            )
            cur.execute(
                f"""SELECT expected_count,expected_hash,status,actual_hash FROM {d}.partition
                        WHERE run_id=%s AND partition_key=%s FOR UPDATE""",
                prefix,
            )
            n, digest, status, prior = cur.fetchone()
            if (n, digest) != expected:
                return self._difference(cur, key, "input_changed", expected[1], "quarantined")
            if status == "quarantined" and prior is None:
                return status
            cur.execute("SAVEPOINT before_copy")
            try:
                if prior is None:
                    for table, items in rows.items():
                        copy_rows(cur, d + "." + table, prefix, items)
                actual = self._readback(cur, key, rows)
                if actual != expected:
                    cur.execute("ROLLBACK TO before_copy")
                    return self._difference(cur, key, "readback", actual[1], "quarantined")
            except (psycopg2.IntegrityError, psycopg2.DataError, ValueError) as exc:
                cur.execute("ROLLBACK TO before_copy")
                return self._difference(
                    cur, key, getattr(exc, "pgcode", None) or "conversion", digest, "failed"
                )
            if prior is not None:
                return status
            cur.execute(
                f"""UPDATE {d}.partition SET imported_count=%s,actual_hash=%s,status='verified',difference_count=0,
                         updated_at=now() WHERE run_id=%s AND partition_key=%s""",
                (*actual, *prefix),
            )
            for reason, ref in issues:
                self._difference(cur, key, reason, sha256(ref.encode()).hexdigest(), "quarantined")
            return "quarantined" if issues else "verified"
