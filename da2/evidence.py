"""Export a verified partition to a new private stream, including its run and schema lineage."""

from base64 import b64encode
from hashlib import sha256
import json
import os

from .db import transaction
from .engine import fingerprint, scalar


def export_partition(engine, key, tables, path):
    with transaction(engine.conn, engine.domain, "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            f"""SELECT r.run_id,r.source_snapshot,r.source_system,r.mapping_version,r.schema_version,
                  p.partition_key,p.expected_count,p.imported_count,p.expected_hash,p.actual_hash,
                  p.difference_count,p.status FROM {engine.domain}.migration_run r
                  JOIN {engine.domain}.partition p USING(run_id) WHERE run_id=%s AND partition_key=%s""",
            (engine.run, key),
        )
        entry = cur.fetchone()
        if not entry or entry[-1] != "verified":
            raise ValueError("not a verified partition")
        meta = dict(zip([c.name for c in cur.description], entry))
        rows = dict(engine.export(cur, key, tables))
        if fingerprint(rows) != (meta["expected_count"], meta["expected_hash"]):
            raise ValueError("incomplete or changed partition")
    digest = sha256()
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:

        def emit(item):
            line = json.dumps(item, sort_keys=True, separators=(",", ":")).encode() + b"\n"
            digest.update(line)
            f.write(line)

        emit(dict(domain=engine.domain, metadata=meta, tables=sorted(rows)))
        for name, values in rows.items():
            for row in values:
                emit([name, [[tag, b64encode(data).decode()] for tag, data in map(scalar, row)]])
    return digest.hexdigest()
