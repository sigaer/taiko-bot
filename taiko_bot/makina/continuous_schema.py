"""Additive continuous-goal tables: goals have no week; evidence and budgets are immutable."""

from .r2_schema import migrate_r2

DDL = (
    """CREATE TABLE continuous_adoption (
        player TEXT PRIMARY KEY REFERENCES player, adopted_at INTEGER NOT NULL)""",
    """CREATE TABLE practice_target (
        id INTEGER PRIMARY KEY, player TEXT NOT NULL REFERENCES player, goal_key TEXT NOT NULL,
        spec TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN
          ('offered','accepted','completed','abandoned','invalid','replaced')),
        started_at INTEGER, baseline TEXT, created_at INTEGER NOT NULL, completed_at INTEGER,
        legacy_id INTEGER UNIQUE REFERENCES mission, reason TEXT NOT NULL DEFAULT '',
        grade TEXT NOT NULL DEFAULT '', UNIQUE(player,goal_key))""",
    """CREATE TABLE practice_observation (
        player TEXT NOT NULL REFERENCES player, chart TEXT NOT NULL, started_at INTEGER NOT NULL,
        baseline TEXT NOT NULL, observation TEXT NOT NULL, PRIMARY KEY(player,chart))""",
    """CREATE TABLE practice_event (
        id INTEGER PRIMARY KEY, player TEXT NOT NULL REFERENCES player, chart TEXT NOT NULL,
        kind TEXT NOT NULL, target_id INTEGER REFERENCES practice_target, event_key TEXT NOT NULL,
        publication TEXT NOT NULL, grade TEXT NOT NULL CHECK(grade IN ('A','B')),
        occurred_at INTEGER, interval_start INTEGER, interval_end INTEGER, reward_week INTEGER,
        spec TEXT NOT NULL, detail TEXT NOT NULL, observed_at INTEGER NOT NULL,
        UNIQUE(player,event_key))""",
    """CREATE TABLE weekly_reward_budget (
        player TEXT NOT NULL REFERENCES player, week INTEGER NOT NULL, policy TEXT NOT NULL,
        legacy_growth INTEGER NOT NULL CHECK(legacy_growth BETWEEN 0 AND 100),
        legacy_used INTEGER NOT NULL CHECK(legacy_used>=0), created_at INTEGER NOT NULL,
        PRIMARY KEY(player,week), FOREIGN KEY(player,week) REFERENCES cycle)""",
    """CREATE TABLE weekly_reward_opportunity (
        player TEXT NOT NULL, week INTEGER NOT NULL, chart TEXT NOT NULL,
        event_id INTEGER REFERENCES practice_event, legacy_reward INTEGER REFERENCES reward,
        slot INTEGER CHECK(slot>0), growth INTEGER NOT NULL CHECK(growth>=0),
        reward_id INTEGER REFERENCES reward, behaviors TEXT NOT NULL DEFAULT '[]',
        settled_publication TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL, recorded_at INTEGER NOT NULL,
        PRIMARY KEY(player,week,chart), UNIQUE(player,week,slot),
        FOREIGN KEY(player,week) REFERENCES weekly_reward_budget,
        CHECK((event_id IS NULL) <> (legacy_reward IS NULL)))""",
    """CREATE TABLE continuous_target_action (
        id INTEGER PRIMARY KEY, player TEXT NOT NULL REFERENCES player,
        target_id INTEGER NOT NULL REFERENCES practice_target, kind TEXT NOT NULL,
        at INTEGER NOT NULL, publication TEXT NOT NULL)""",
    'CREATE INDEX practice_target_player ON practice_target(player,status,id)',
    'CREATE INDEX practice_event_player ON practice_event(player,id)',
    'CREATE INDEX practice_event_week ON practice_event(player,reward_week,id)',
)


def migrate_continuous(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='continuous_adoption'").fetchone():
        for statement in DDL:
            conn.execute(statement)
    conn.execute('CREATE TABLE IF NOT EXISTS practice_delivery_sync ('
                 'player TEXT NOT NULL REFERENCES player, delivery INTEGER NOT NULL, digest TEXT NOT NULL,'
                 'reason TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(player,delivery))')
    conn.execute('CREATE TABLE IF NOT EXISTS practice_target_exposure ('
                 'target INTEGER NOT NULL REFERENCES practice_target, delivery INTEGER NOT NULL,'
                 'action TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(target,delivery,action))')
    conn.execute('CREATE INDEX IF NOT EXISTS practice_exposure_delivery ON practice_target_exposure(delivery,action,target)')
    conn.execute('CREATE INDEX IF NOT EXISTS practice_event_chart ON practice_event(player,chart,kind)')
    conn.execute("CREATE TABLE IF NOT EXISTS practice_evidence_gap (player TEXT NOT NULL REFERENCES player, "
                 "chart TEXT NOT NULL, end_publication TEXT NOT NULL, end_sequence INTEGER NOT NULL, "
                 "started_at INTEGER NOT NULL, observation TEXT NOT NULL, PRIMARY KEY(player,chart,end_publication))")
    conn.execute("CREATE TABLE IF NOT EXISTS practice_first_grant (player TEXT PRIMARY KEY REFERENCES player, "
                 "snapshot TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS practice_pending_goal (player TEXT NOT NULL REFERENCES player, "
                 "target INTEGER NOT NULL REFERENCES practice_target, PRIMARY KEY(player,target))")
    conn.execute("CREATE TABLE IF NOT EXISTS practice_sync_cursor (player TEXT PRIMARY KEY REFERENCES player, "
                 "version TEXT NOT NULL, week INTEGER NOT NULL, evaluated_at INTEGER NOT NULL, "
                 "next_grace INTEGER, delivery INTEGER NOT NULL, counts TEXT NOT NULL, retry_scope TEXT NOT NULL)")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='makina_visit'").fetchone():
        _visits(conn)
    migrate_r2(conn)
    conn.execute('CREATE INDEX IF NOT EXISTS makina_visit_request ON makina_visit(request_key)')
    conn.execute('CREATE INDEX IF NOT EXISTS makina_intent_event ON makina_send_intent(event_key)')
    conn.execute('CREATE INDEX IF NOT EXISTS practice_event_kind_order ON practice_event(player,kind,id)')
    conn.execute('CREATE INDEX IF NOT EXISTS practice_event_chart_time ON practice_event(player,chart,occurred_at,kind) '
                 'WHERE occurred_at IS NOT NULL')
    conn.execute('CREATE INDEX IF NOT EXISTS practice_event_revision ON practice_event(player,event_key) '
                 "WHERE substr(event_key,1,9)='revision/'")
    for table in ('practice_event', 'weekly_reward_budget', 'weekly_reward_opportunity', 'continuous_target_action',
                  'practice_delivery_sync', 'practice_target_exposure', 'makina_visit', 'makina_visit_event'):
        for operation in ('UPDATE', 'DELETE'):
            conn.execute(f'CREATE TRIGGER IF NOT EXISTS {table}_no_{operation} BEFORE {operation} ON {table} '
                         "BEGIN SELECT RAISE(ABORT,'immutable continuous practice history'); END")


def _visits(conn):
    # Only ids, rebuilt from the existing settlement pass. No target, score or reward copies.
    conn.execute("CREATE TABLE makina_goal_hint (player TEXT PRIMARY KEY REFERENCES player, choices TEXT NOT NULL)")
    conn.execute("""CREATE TABLE makina_visit (
        id INTEGER PRIMARY KEY, player TEXT NOT NULL REFERENCES player, request_key TEXT NOT NULL,
        delivered_at INTEGER NOT NULL,
        kind TEXT NOT NULL DEFAULT 'visit' CHECK(kind IN ('visit','held_sheet','unidentified')),
        page TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', score_key TEXT NOT NULL DEFAULT '',
        copy_id TEXT NOT NULL DEFAULT '', bond_level INTEGER, reference TEXT NOT NULL DEFAULT '{}',
        UNIQUE(player,request_key))""")
    conn.execute("""CREATE TABLE makina_visit_event (
        player TEXT NOT NULL, event_key TEXT NOT NULL, request_key TEXT NOT NULL,
        PRIMARY KEY(player,event_key),
        FOREIGN KEY(player,request_key) REFERENCES makina_visit(player,request_key))""")
    conn.execute("CREATE INDEX visit_player_time ON makina_visit(player,kind,delivered_at,id)")
    conn.execute("CREATE INDEX visit_copy_time ON makina_visit(player,delivered_at,id) WHERE copy_id<>''")
    conn.execute("CREATE INDEX IF NOT EXISTS practice_event_publication ON practice_event(player,chart,publication,id)")
    conn.execute("CREATE INDEX IF NOT EXISTS practice_event_target ON practice_event(player,target_id,kind,id)")
    conn.execute("CREATE INDEX IF NOT EXISTS practice_event_chart_order ON practice_event(player,chart,kind,id)")
    conn.execute("CREATE INDEX IF NOT EXISTS practice_event_observed ON practice_event(player,observed_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS practice_target_recent ON practice_target(player,id)")
