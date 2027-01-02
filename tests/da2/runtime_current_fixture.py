"""Make a single synthetic sealed current for a private cross-application test."""

import os
import re
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from da2.db import SQL, install, laboratory
from da2.payload import engine
from da2.runtime import activate
from da2.runtime_current_import import promote_current
from da2.score_repo import import_source
from da2.snapshot import Snapshot
from da2.slim.backfill import backfill


def main(run, sid):
    if os.getenv("DA2_TEST_DB") != "da2_wave1_test" or not re.fullmatch("[0-9]{1,25}", sid):
        raise ValueError("requires a synthetic integration run")
    run = str(UUID(run))
    with laboratory() as conn, TemporaryDirectory() as root:
        install(conn, "score", SQL / "score.sql")
        activate(conn, "score", run)
        data = b'{"profile":{},"achievement":{},"songs":[{"song_no":1001,"level":3,"high_score":345678}]}'
        (Path(root) / (sid + "data.json")).write_bytes(data)
        offline = engine(conn, str(uuid4()))
        if import_source(offline, Snapshot(Path(root), sid)) != "quarantined":
            raise ValueError("unexpected synthetic current status")
        promote_current(conn, offline.run, run, "score/" + sha256(sid.encode()).hexdigest())
        # The current reader consumes the SLIM receipt, not the pre-cutover seal.
        report = backfill(conn, run, apply=True, only=[sid])
        if not report["applied"] or report["candidates"] != 1:
            raise ValueError("expected one synthetic imported score")


if __name__ == "__main__":
    main(*sys.argv[1:])
