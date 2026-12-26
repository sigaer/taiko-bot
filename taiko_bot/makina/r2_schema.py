"""Tables of the second R2 round. Rebuildable projections and player choices only; no score, goal or reward copies."""

DDL = (
    """CREATE TABLE IF NOT EXISTS makina_setting (
        player TEXT NOT NULL REFERENCES player, name TEXT NOT NULL, value TEXT NOT NULL,
        updated_at INTEGER NOT NULL, PRIMARY KEY(player,name))""",
    """CREATE TABLE IF NOT EXISTS equipped_item (
        player TEXT NOT NULL, slot TEXT NOT NULL, item_id TEXT NOT NULL, PRIMARY KEY(player,slot),
        FOREIGN KEY(player,item_id) REFERENCES inventory_entitlement(player,item_id))""",
    """CREATE TABLE IF NOT EXISTS personal_memory (
        player TEXT NOT NULL REFERENCES player, memory_key TEXT NOT NULL, number INTEGER NOT NULL CHECK(number>0),
        kind TEXT NOT NULL, chart TEXT NOT NULL DEFAULT '', sort_at INTEGER NOT NULL,
        occurred_at INTEGER, interval_start INTEGER, interval_end INTEGER,
        detail TEXT NOT NULL, recorded_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), favorite_at INTEGER,
        PRIMARY KEY(player,memory_key), UNIQUE(player,number))""",
    """CREATE TABLE IF NOT EXISTS practice_checklist (
        player TEXT NOT NULL REFERENCES player, chart TEXT NOT NULL, position INTEGER NOT NULL,
        target_id INTEGER REFERENCES practice_target, role TEXT NOT NULL CHECK(role IN ('warmup','continue','challenge','free')),
        origin TEXT NOT NULL, added_at INTEGER NOT NULL, PRIMARY KEY(player,chart))""",
    """CREATE TABLE IF NOT EXISTS makina_review (
        player TEXT NOT NULL REFERENCES player, kind TEXT NOT NULL CHECK(kind IN ('week','month','season','year')),
        start_at INTEGER NOT NULL, end_at INTEGER NOT NULL CHECK(end_at>start_at), basis TEXT NOT NULL,
        payload TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), PRIMARY KEY(player,kind,start_at))""",
    'CREATE INDEX IF NOT EXISTS memory_order ON personal_memory(player,sort_at,number)',
    'CREATE INDEX IF NOT EXISTS memory_kind ON personal_memory(player,kind,sort_at,number)',
    'CREATE INDEX IF NOT EXISTS checklist_order ON practice_checklist(player,position)',
)


# One row per event being celebrated. The key makes the claim exclusive across processes.
DELIVERY_DDL = """CREATE TABLE IF NOT EXISTS makina_send_intent (
    player TEXT NOT NULL REFERENCES player, event_key TEXT NOT NULL, attempt TEXT NOT NULL,
    claimed_at INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'sending' CHECK(state IN ('sending','unknown')),
    PRIMARY KEY(player,event_key))"""


# Same columns as growth_009. Drop and rebuild from immutable evidence if necessary.
PROGRESS_DDL = (
    """CREATE TABLE IF NOT EXISTS makina_progress (
        player TEXT NOT NULL REFERENCES player,
        kind TEXT NOT NULL CHECK(kind IN ('account','chart','week','gold')),
        name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(player,kind,name))""",
    'CREATE INDEX IF NOT EXISTS practice_event_kind_order ON practice_event(player,kind,id)',
    'CREATE INDEX IF NOT EXISTS practice_event_chart_time ON practice_event(player,chart,occurred_at,kind) '
    'WHERE occurred_at IS NOT NULL',
)


def migrate_delivery(conn):
    conn.execute(DELIVERY_DDL)


def migrate_r2(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='makina_review' AND type='table'").fetchone():
        for statement in DDL:
            conn.execute(statement)
    migrate_delivery(conn)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='makina_progress' AND type='table'").fetchone():
        for statement in PROGRESS_DDL:
            conn.execute(statement)
