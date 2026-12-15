"""Fixed read-only dashboard projection. No incoming SQL, paths or account selectors."""
import json
import os
import pwd
import socket
import struct
import sys

from da2.ops.production import acceptance, settings
from da2.ops.resident import check_identity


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
        cur.execute(
            """WITH uploads AS (
                 SELECT source_id, coalesce(to_timestamp(mtime_ns/1e9),sort_time) AS stamp
                 FROM score.history_snapshot WHERE run_id=%s AND logical_name ~ '(^|/)data_.*[.]json$'
               )
               SELECT (stamp AT TIME ZONE 'Asia/Shanghai')::date::text, count(*),
                      count(DISTINCT source_id),count(*) FILTER (WHERE stamp >= now()-interval '24 hours'),
                      count(DISTINCT source_id) FILTER (WHERE stamp >= now()-interval '24 hours')
               FROM uploads GROUP BY GROUPING SETS ((), ((stamp AT TIME ZONE 'Asia/Shanghai')::date::text)) ORDER BY 1""", (run,)
        )
        *days, totals = cur.fetchall()
    return dict(bindings=bindings, growth=growth, uploads=dict(
        totalUploads=totals[1], uploads24h=totals[3], uploaders24h=totals[4],
        dailyUploads=[dict(day=d, count=n, uploaders=u) for d, n, u, _, _ in days[-30:]]
    ))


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
