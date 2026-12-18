"""Fixed read-only dashboard projection. No incoming SQL, paths or account selectors."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
import pwd
import socket
import struct
import sys

from da2.ops.production import acceptance, settings
from da2.ops.resident import check_identity


# The origin is read out of each stored payload once: every further reference
# to the payload column would decompress the whole observation again.
HISTORY = """WITH o AS MATERIALIZED (
      SELECT sp.source_id, sp.stored_at, sp.snapshot_key, sp.payload->'origin' AS origin
      FROM da2_slim.score_snapshot sp JOIN da2_slim.score_source s ON s.id=sp.source_id
      WHERE s.extra->>'current_present'='true')
    SELECT DISTINCT ON (source_id, origin->>'logical_name')
           source_id, origin->>'logical_name',
           coalesce((origin->>'mtime_ns')::numeric, extract(epoch FROM stored_at)*1e9)
    FROM o
    WHERE origin->>'logical_name' ~* %s
      AND coalesce(origin->>'visible','false')='true'
      AND coalesce(origin->>'deleted','false')<>'true'
    ORDER BY source_id, origin->>'logical_name',
             coalesce((origin->>'sequence')::bigint,-1) DESC, stored_at DESC, snapshot_key DESC"""


def history_files(cur, pattern):
    """The history index of every current source, as the score reader builds it."""
    cur.execute(HISTORY, (pattern,))
    return {(source, name): int(stamp) for source, name, stamp in cur}


def upload_stats(cur, run):
    """Count the visible history files of the six-table core by upload day."""
    files = history_files(cur, '^history/data_.+[.]json$')
    days, people = Counter(), defaultdict(set)
    shanghai = timezone(timedelta(hours=8))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    recent, uploaders = 0, set()
    for (source, name), ns in files.items():
        stamp = datetime.fromtimestamp(ns / 1e9, timezone.utc)
        day = stamp.astimezone(shanghai).date().isoformat()
        days[day] += 1
        people[day].add(source)
        if stamp >= cutoff:
            recent += 1
            uploaders.add(source)
    return dict(totalUploads=sum(days.values()), uploads24h=recent, uploaders24h=len(uploaders),
                dailyUploads=[dict(day=d, count=days[d], uploaders=len(people[d])) for d in sorted(days)[-30:]])


def projection(run):
    with acceptance("principal") as cur:
        cur.execute(
            """SELECT DISTINCT CASE
                 WHEN qq ~ '^qq_official:[A-Za-z0-9_-]+$' THEN 'official'
                 WHEN qq ~ '^(onebot_v11:)?[0-9]+$' THEN 'qq' END AS channel, id, source
               FROM principal.bind WHERE run_id=%s""", (run,)
        )
        bindings = [dict(channel=c, id=i, source=s) for c, i, s in cur if c]
        cur.execute(
            """SELECT created_at::date::text, count(*) FROM principal.bind
               WHERE run_id=%s AND created_at >= (now() AT TIME ZONE 'Asia/Shanghai') - interval '30 days'
               GROUP BY 1 ORDER BY 1""", (run,)
        )
        growth = dict(cur.fetchall())
    with acceptance("score") as cur:
        uploads = upload_stats(cur, run)
    return dict(bindings=bindings, growth=growth, uploads=uploads)


def owners(cur):
    cur.execute("""SELECT id, coalesce(nullif(extra->'profile'->>'mydon_name',''),
                                       extra->'profile'->'gameCostume'->>'mydon_name','')
                   FROM da2_slim.score_source WHERE extra->>'current_present'='true' ORDER BY id""")
    people = {key: [name.strip(), 0] for key, name in cur}
    edits = history_files(
        cur, '^history/data_.*_(web-account|manual-score|manual-score-delete|web-score-import)[.]json$')
    latest = {}
    for (source, _), ns in edits.items():
        latest[source] = max(latest.get(source, 0), ns)
    for key, ns in latest.items():
        if key in people and ns:
            people[key][1] = ns / 1000000
    return people


def archive_owners(run):
    """Only current player nicknames and last manual corrections for the archive search."""
    with acceptance("score") as cur:
        return dict(owners=owners(cur))


def main():
    check_identity("bot")
    with socket.socket(fileno=os.dup(0)) as sock:
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != pwd.getpwnam("taiko-viewer").pw_uid or sock.getsockname() != "/run/taiko-da2-dashboard.sock":
            raise PermissionError("Invalid dashboard peer")
        # Previous dashboard readers send nothing. An archive reader writes a single
        # fixed command, without a user selector or any query parameters.
        sock.settimeout(0.3)
        try:
            command = sock.recv(1)
        except TimeoutError:
            command = b""
        if command not in (b"", b"A"):
            raise ValueError("Invalid dashboard command")
    run = settings()[1]
    result = archive_owners(run) if command else projection(run)
    sys.stdout.write(json.dumps(dict(run=run, **result)))


if __name__ == "__main__":
    main()
