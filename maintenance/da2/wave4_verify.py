"""Final, aggregate-only assertions over the isolated write trial."""

from wave3 import require
from wave4 import ROLES, SECRET, DB

# The original failed delivery is retained. Scope all post-fix counts to the second player.
COUNTS = {
    "score.head WHERE sequence=3": 2,
    "score.live_receipt WHERE scope_key='94000044003'": 3,
    "score.live_chart WHERE scope_key='94000044003'": 12,
    "score.live_watch WHERE scope_key='94000044003'": 4,
    "portfolio.live_batches WHERE scope_key='94000044003'": 1,
    "portfolio.live_events WHERE scope_key='94000044003' AND type='RecommendationDelivered'": 4,
    "portfolio.live_bot_sheet_delivery WHERE scope_key='94000044001'": 2,
    "portfolio.live_bot_sheet_delivery WHERE scope_key='94000044003'": 1,
    "growth.practice_delivery_sync WHERE player='94000044003'": 1,
    "growth.practice_event WHERE player='94000044003'": 8,
    "growth.reward WHERE kind='PracticeReward'": 4,
    "growth.reward WHERE kind='CompensationTier' AND sand=10": 1,
    "growth.reward WHERE kind='wave4_fixture' AND sand=50": 1,
    "growth.purchase WHERE price=60 AND player='94000044003'": 1,
    "growth.purchase": 1,
    "community.forum_feedback": 1,
    "community.forum_threads WHERE status='hidden'": 1,
    "community.forum_moderation_logs": 1,
    "ugc.chart_tips WHERE status='hidden'": 1,
    "ugc.chart_difficulty_votes": 1,
    "ugc.chart_ugc_moderation_logs": 1,
    "community.write_receipt WHERE result IS NOT NULL": 3,
    "ugc.write_receipt WHERE result IS NOT NULL": 1,
    "identity.write_receipt WHERE result IS NOT NULL": 4,
    "identity.web_taiko_bindings": 0,
    "identity.binding_proof WHERE consumed_at IS NOT NULL": 2,
    "identity.web_taiko_binding_revocations": 2,
    "identity.live_session": 0,
    "product.web_data_sync_logs": 1,
    "product.web_data_sync_receipts WHERE log_id IS NULL": 0,
    "score.outbox WHERE kind='score.acquire' AND status='delivered'": 1,
    "score.outbox": 7,
    "portfolio.inbox": 6,
    "portfolio.outbox": 6,
    "growth.inbox": 1,
    "control.outbox": 1,
}
LINKS = {
    "goals started before play week, credited to play week and completed next week": (
        4,
        """
    growth.practice_target t JOIN growth.practice_event e ON e.player=t.player AND t.id=e.target_id AND e.kind='goal'
    JOIN growth.weekly_reward_opportunity o ON o.player=t.player AND e.reward_week=o.week AND o.chart=e.chart
    JOIN growth.reward r ON r.id=o.reward_id AND r.player=t.player AND r.week=e.reward_week
    WHERE t.player='94000044003' AND t.status='completed' AND t.started_at<e.reward_week
    AND t.completed_at>=e.reward_week+604800""",
    ),
    "paired Score, Portfolio receipts and tasks": (
        6,
        """
    score.outbox s JOIN portfolio.inbox i USING(operation_id,aggregate_id,sequence,digest)
    JOIN portfolio.outbox o USING(operation_id,aggregate_id,sequence,digest,effect_ref)
    WHERE s.status='delivered' AND o.status='delivered' AND i.producer='score'
    AND s.kind='score.published' AND o.kind='portfolio.observe'""",
    ),
    "paired settlement": (
        1,
        """control.outbox s JOIN growth.inbox i USING(operation_id,aggregate_id,sequence,digest)
    WHERE s.status='delivered' AND i.producer='control'""",
    ),
    "sync receipt and log": (
        1,
        """product.web_data_sync_receipts r JOIN product.web_data_sync_logs l
    ON r.log_id=l.id AND l.user_id=r.user_id AND l.taiko_id=r.taiko_id WHERE l.status='success'""",
    ),
}


def grants(cur):
    cur.execute(
        """SELECT count(*) FROM information_schema.role_table_grants
                    WHERE grantee=ANY(%s)""",
        (ROLES,),
    )
    require(cur.fetchone() == (0,))
    cur.execute("""SELECT grantee,table_schema,table_name,privilege_type FROM information_schema.role_table_grants
        WHERE grantee LIKE 'da2%app' AND (
            grantee<>'da2_'||table_schema||'_app' OR privilege_type IN ('TRUNCATE','REFERENCES','TRIGGER')
            OR (table_name IN ('migration_run','partition','schema_history') AND privilege_type<>'SELECT'))""")
    require(
        set(cur)
        == {
            ("da2_score_app", "principal", "bindings", "SELECT"),
            ("da2_score_app", "principal", "binding_states", "SELECT"),
            ("da2_score_app", "score", "partition", "INSERT"),
        }
    )
    cur.execute("""SELECT count(*) FROM pg_roles WHERE rolname LIKE 'da2%app'
            AND (rolsuper OR rolreplication OR rolcreatedb OR rolcreaterole OR rolbypassrls)""")
    require(cur.fetchone() == (0,))
    print("direct table grants 0, elevated app roles 0, score authorization views read only")


def finish(cur, apply):
    cur.execute("SELECT count(*) FROM pg_roles WHERE rolcanlogin AND rolname<>'taiko_db_admin'")
    require(cur.fetchone() == (0,))
    cur.execute(
        "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND usename<>'taiko_db_admin'"
    )
    require(cur.fetchone() == (0,))
    grants(cur)
    checks = {k: (v, k) for k, v in COUNTS.items()}
    for name, (expected, sql) in (checks | LINKS).items():
        cur.execute("SELECT count(*) FROM " + sql)
        value = cur.fetchone()[0]
        print(name, value)
        require(value == expected)
    cur.execute("""SELECT (SELECT count(*) FROM identity.web_user_sessions),
        (SELECT count(*) FROM identity.session_revocation)""")
    sessions, revoked = cur.fetchone()
    print("sessions created", sessions, "revocations", revoked)
    require(sessions == revoked and sessions >= 2)
    for d in ("score", "growth", "control", "portfolio", "identity", "product", "community", "ugc"):
        cur.execute(f"SELECT count(*) FROM {d}.outbox WHERE status<>'delivered'")
        require(cur.fetchone() == (0,))
    print("unacknowledged tasks 0")
    if apply:
        for r in ROLES:
            cur.execute(f"REVOKE CONNECT ON DATABASE {DB} FROM {r}")
            cur.execute("SELECT has_database_privilege(%s,current_database(),'CONNECT')", (r,))
            require(cur.fetchone() == (False,))


def retire_password():
    if SECRET.exists():
        require(SECRET.resolve() == SECRET and SECRET.stat().st_uid == 0 and SECRET.stat().st_nlink == 1)
        require(SECRET.is_file() and SECRET.stat().st_size == 64 and not SECRET.stat().st_mode & 0o077)
        SECRET.unlink()
    print("isolated database sealed, temporary password retired")
