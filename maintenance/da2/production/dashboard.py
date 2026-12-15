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


def upload_stats(cur, run):
    """Combine the current publication and recovered history just as read_index does."""
    cur.execute("""SELECT source_id,logical_name FROM score.tombstone WHERE run_id=%s""", (run,))
    deleted = set(cur.fetchall())
    cur.execute("""SELECT source_id FROM score.source WHERE run_id=%s AND current_present""", (run,))
    live = {row[0] for row in cur}
    cur.execute("""SELECT source_id,logical_name,to_timestamp(mtime_ns/1e9),partition_key,digest
                   FROM score.visible_document WHERE run_id=%s AND logical_name ~* '^history/data_.+[.]json$'""", (run,))
    files, candidates = {}, {}
    for source, name, stamp, partition, digest in cur:
        files[source, name] = stamp
        if "_legacy-baseline_" in name:
            candidates[source, name] = partition, digest
    cur.execute("""SELECT source_id,logical_name,coalesce(to_timestamp(mtime_ns/1e9),sort_time)
                   FROM score.history_snapshot WHERE run_id=%s""", (run,))
    restored = Counter()
    for source, name, stamp in cur:
        key = source, name
        if source in live and key not in deleted and key not in files:
            restored[source] += 1
            files[key] = stamp
    # Exclude a cutover copy only if the whole baseline is present and its
    # original document was identified in both its file name and metadata.
    cur.execute("""SELECT source_id,baseline_digest,files-gaps FROM score.history_recovery
                   WHERE run_id=%s AND matches_current""", (run,))
    copies = {source: baseline for source, baseline, total in cur if total and restored[source] == total}
    for (source, name), (partition, digest) in candidates.items():
        baseline = copies.get(source)
        if baseline and "_legacy-baseline_" + baseline[:16] in name:
            cur.execute("""SELECT 1 FROM score.field_value WHERE run_id=%s AND partition_key=%s AND source_id=%s
                         AND digest=%s AND path='/_meta/baseline_original_sha256' AND text_value=%s""",
                        (run, partition, source, digest, baseline))
            if cur.fetchone():
                del files[source, name]
    days, people = Counter(), defaultdict(set)
    shanghai = timezone(timedelta(hours=8))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    recent, uploaders = 0, set()
    for (source, name), stamp in files.items():
        if not name.lower().startswith("history/data_") or not name.lower().endswith(".json"):
            continue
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


def archive_owners(run):
    """Only current player nicknames and last manual corrections for the archive search."""
    with acceptance("score") as cur:
        cur.execute("""
            SELECT s.source_id,
                   coalesce(nullif(max(f.text_value) FILTER (WHERE f.path='/profile/mydon_name'),''),
                            max(f.text_value) FILTER (WHERE f.path='/profile/gameCostume/mydon_name'),'')
            FROM score.source s
            LEFT JOIN score.current_seal c USING(run_id,partition_key,source_id)
            LEFT JOIN score.visible_document v ON (v.run_id,v.partition_key,v.source_id)=
               (s.run_id,s.partition_key,s.source_id) AND v.logical_name='current'
            LEFT JOIN score.field_value f ON (f.run_id,f.partition_key,f.source_id,f.digest)=
               (s.run_id,s.partition_key,s.source_id,coalesce(v.digest,c.digest))
             AND f.path IN ('/profile/mydon_name','/profile/gameCostume/mydon_name')
            WHERE s.run_id=%s AND s.current_present AND coalesce(v.digest,c.digest) IS NOT NULL
            GROUP BY s.source_id ORDER BY s.source_id""", (run,))
        people = {key: [name.strip(), 0] for key, name in cur}
        cur.execute("""
            WITH edits AS (
              SELECT source_id,logical_name,mtime_ns FROM score.visible_document WHERE run_id=%s
               AND logical_name ~ '^history/data_.*_(web-account|manual-score|manual-score-delete|web-score-import)[.]json$'
              UNION ALL
              SELECT h.source_id,h.logical_name,h.mtime_ns FROM score.history_snapshot h
               WHERE h.run_id=%s
                AND h.logical_name ~ '(^|/)data_.*_(web-account|manual-score|manual-score-delete|web-score-import)[.]json$'
                AND NOT EXISTS (SELECT FROM score.tombstone t WHERE
                 (t.run_id,t.partition_key,t.source_id,t.logical_name)=(h.run_id,h.partition_key,h.source_id,h.logical_name))
            )
            SELECT source_id,max(mtime_ns) FROM edits GROUP BY source_id""", (run, run))
        for key, ns in cur:
            if key in people and ns:
                people[key][1] = int(ns) / 1000000
    return dict(owners=people)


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
