"""Seal the application grant only after reconciliation. No LOGIN or traffic change."""

from hashlib import sha256
from pathlib import Path
import os

from da2.ops.access import BUDGET
from wave3 import RUN, HERE, require

ENV = Path("/etc/taiko-da2/accepted-run.env")
DOMAINS = sorted({d for _, names in BUDGET.values() for d in names})


def reconcile(cur):
    h = sha256()
    count = 0
    for d in DOMAINS:
        cur.execute(
            f"""SELECT partition_key,actual_hash,imported_count FROM {d}.partition JOIN
            {d}.migration_run USING(run_id) WHERE run_id=%s AND source_system='runtime'
            AND source_snapshot=%s AND mapping_version='business-1'
            AND schema_version=(SELECT max(version) FROM {d}.schema_history)
            AND status='verified' AND difference_count=0 AND actual_hash=expected_hash
            AND imported_count=expected_count ORDER BY partition_key""",
            (RUN, RUN),
        )
        pages = cur.fetchall()
        cur.execute(f"SELECT count(*) FROM {d}.partition WHERE run_id=%s", (RUN,))
        require(("runtime", "runtime", 0) in pages and len(pages) == cur.fetchone()[0])
        count += len(pages)
        h.update(repr((d, pages)).encode())
    require(count == len(DOMAINS) + 2035 + 250)
    for domain, n, rows in [("portfolio", 115, 6428), ("score", 111, 7784)]:
        cur.execute(
            f"""SELECT scope_key,logical_hash,projected_hash,rows FROM {domain}.live_shard_source
                     WHERE run_id=%s AND source_run<>run_id ORDER BY scope_key""",
            (RUN,),
        )
        values = cur.fetchall()
        require(len(values) == n and sum(r[-1] for r in values) == rows)
        h.update(repr(values).encode())
    cur.execute(
        """SELECT rows,projected_hash FROM growth.ledger_source
                  WHERE run_id=%s AND source_run<>run_id""",
        (RUN,),
    )
    ledger = cur.fetchall()
    require(len(ledger) == 1 and ledger[0][0] == 18755)
    h.update(repr(ledger).encode())
    cur.execute(
        """SELECT count(*) FROM score.promotion p JOIN score.partition m ON
                (p.source_run,p.partition_key,p.original_hash)=(m.run_id,m.partition_key,m.actual_hash)
                JOIN score.migration_run r ON m.run_id=r.run_id
                WHERE p.run_id=%s AND p.source_run<>p.run_id AND r.source_system='publication-manifest'""",
        (RUN,),
    )
    require(cur.fetchone() == (2035,))
    for table, n in [
        ("score.current_seal", 1500),
        ("score.head", 535),
        ("catalog.dataset", 8),
        ("catalog.rating_parameter", 13),
        ("compute.input_revision", 4),
        ("identity.web_user_accounts", 861),
        ("identity.web_taiko_bindings", 790),
        ("product.web_data_sync_receipts", 403),
        ("community.forum_feedback", 1),
    ]:
        cur.execute(f"SELECT count(*) FROM {table} WHERE run_id=%s", (RUN,))
        require(cur.fetchone() == (n,))
    cur.execute(
        """SELECT count(*) FROM product.web_data_sync_receipts r LEFT JOIN product.web_data_sync_logs l
        ON (r.run_id,r.log_id,r.user_id,r.taiko_id)=(l.run_id,l.id,l.user_id,l.taiko_id)
        WHERE r.run_id=%s AND l.id IS NULL""",
        (RUN,),
    )
    require(cur.fetchone() == (0,))
    require(h.hexdigest() == "3074b2f0baa08412706fa7ba6fcd17bd88e16c7d5bc0964de1ebbf396c0723ca")
    print("runtime", RUN, "domains", len(DOMAINS), "partitions", count, "receipt root", h.hexdigest())


def align(cur):
    cur.execute(
        """SELECT table_schema||'.'||table_name,column_name,
        pg_get_serial_sequence(table_schema||'.'||table_name,column_name) FROM information_schema.columns
        WHERE is_identity='YES' AND table_schema=ANY(%s)""",
        (DOMAINS,),
    )
    ids = list(cur) + [
        ("score.public_score_tokens", "id", "score.public_token_id_seq"),
        ("score.web_song_locks", "id", "score.song_lock_id_seq"),
    ]
    for table, column, sequence in ids:
        cur.execute(f"SELECT max({column}) FROM {table}")
        top = cur.fetchone()[0]
        cur.execute(f"SELECT last_value,is_called FROM {sequence}")
        current, used = cur.fetchone()
        if top and (top > current or top == current and not used):
            cur.execute("SELECT setval(%s,%s,true)", (sequence, top))


def run(conn, apply):
    value = "TAIKO_DA2_RUN_ID=" + RUN + "\n"
    require(
        not ENV.is_symlink()
        and (
            not ENV.exists()
            or ENV.read_text() == value
            and ENV.stat().st_uid == 0
            and not ENV.stat().st_mode & 0o077
        )
    )
    with conn, conn.cursor() as cur:
        reconcile(cur)
        if not apply:
            if ENV.exists():
                verify_grants(cur)
            return
        cur.execute("SELECT to_regclass('da2_endpoint.business_grant')")
        if cur.fetchone() == (None,):
            cur.execute((HERE / "production/run_scope.sql").read_text())
        cur.execute((HERE / "production/source_scope.sql").read_text())
        align(cur)
        for name in BUDGET:
            cur.execute(
                """INSERT INTO da2_endpoint.business_grant(login,run_id) VALUES(%s,%s)
                       ON CONFLICT DO NOTHING""",
                ("taiko_" + name, RUN),
            )
        verify_grants(cur)
    if not ENV.exists():
        with os.fdopen(os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.write(value)


def verify_grants(cur):
    cur.execute("SELECT login,run_id FROM da2_endpoint.business_grant")
    require(dict(cur) == {"taiko_" + name: RUN for name in BUDGET})
    cur.execute("""SELECT polname,count(*) FROM pg_policy WHERE NOT polpermissive
                  AND polname IN ('pinned_run','practice_source','addressable_source') GROUP BY polname""")
    require(dict(cur) == {"pinned_run": 160, "practice_source": 4, "addressable_source": 1})
    print("verified grants 5 pinned policies 160 practice 4 source 1")
