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


def main():
    check_identity("bot")
    with socket.socket(fileno=os.dup(0)) as sock:
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != pwd.getpwnam("taiko-viewer").pw_uid or sock.getsockname() != "/run/taiko-da2-dashboard.sock":
            raise PermissionError("Invalid dashboard peer")
    run = settings()[1]
    sys.stdout.write(json.dumps(dict(run=run, **projection(run))))


if __name__ == "__main__":
    main()
