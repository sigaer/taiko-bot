"""Transactional Makina-only SQLite schema, version 1 (application ID 'MAKI')."""

APPLICATION_ID = 0x4D414B49
VERSION = 1

SCHEMA = """
CREATE TABLE player (
    player TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
    first_publication TEXT NOT NULL, last_publication TEXT NOT NULL
);
CREATE TABLE profile (
    player TEXT PRIMARY KEY REFERENCES player, exp INTEGER NOT NULL DEFAULT 0 CHECK(exp >= 0),
    sand INTEGER NOT NULL DEFAULT 0 CHECK(sand >= 0), bond INTEGER NOT NULL DEFAULT 0 CHECK(bond >= 0)
);
CREATE TABLE cycle (
    player TEXT NOT NULL REFERENCES player, week INTEGER NOT NULL, end_at INTEGER NOT NULL,
    grace_end INTEGER NOT NULL, frozen_publication TEXT NOT NULL, rules TEXT NOT NULL,
    starting_crowns TEXT NOT NULL, original_cap INTEGER NOT NULL, closed_at INTEGER,
    PRIMARY KEY(player, week)
);
CREATE TABLE mission (
    id INTEGER PRIMARY KEY, player TEXT NOT NULL, week INTEGER NOT NULL,
    spec TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN (
      'offered','accepted','completed','abandoned','invalid','replaced','expired')),
    accepted_at INTEGER, completed_at INTEGER, baseline TEXT, observation TEXT,
    pending_evidence INTEGER NOT NULL DEFAULT 1 CHECK(pending_evidence IN (0,1)),
    reason TEXT NOT NULL DEFAULT '', grade TEXT NOT NULL DEFAULT '', replaces INTEGER,
    UNIQUE(player,week,id),
    FOREIGN KEY(player,week) REFERENCES cycle,
    FOREIGN KEY(player,week,replaces) REFERENCES mission(player,week,id)
);
CREATE TABLE evidence_event (
    id INTEGER PRIMARY KEY, player TEXT NOT NULL, week INTEGER NOT NULL, mission_id INTEGER NOT NULL,
    publication TEXT NOT NULL, reference TEXT NOT NULL, grade TEXT NOT NULL,
    achieved INTEGER NOT NULL CHECK(achieved IN (0,1) AND (achieved=0 OR grade IN ('A','B'))),
    reason TEXT NOT NULL,
    occurred_at TEXT, interval_start TEXT, interval_end TEXT, observed_at INTEGER NOT NULL,
    rule_version TEXT NOT NULL,
    UNIQUE(player,mission_id,publication,rule_version),
    UNIQUE(player,week,mission_id,id),
    FOREIGN KEY(player,week,mission_id) REFERENCES mission(player,week,id)
);
CREATE TABLE crown_milestone (
    player TEXT NOT NULL, chart TEXT NOT NULL, stage INTEGER NOT NULL CHECK(stage BETWEEN 1 AND 3),
    week INTEGER NOT NULL, mission_id INTEGER NOT NULL, evidence_id INTEGER NOT NULL,
    PRIMARY KEY(player,chart,stage),
    FOREIGN KEY(player,week,mission_id,evidence_id) REFERENCES evidence_event(player,week,mission_id,id)
);
CREATE TABLE reward (
    id INTEGER PRIMARY KEY, player TEXT NOT NULL, week INTEGER NOT NULL, kind TEXT NOT NULL,
    entitlement TEXT NOT NULL, tier INTEGER, mission_id INTEGER, evidence_id INTEGER,
    raw INTEGER NOT NULL DEFAULT 0 CHECK(raw >= 0),
    exp INTEGER NOT NULL DEFAULT 0 CHECK(exp >= 0), sand INTEGER NOT NULL DEFAULT 0 CHECK(sand >= 0),
    bond INTEGER NOT NULL DEFAULT 0 CHECK(bond >= 0), at INTEGER NOT NULL, reason TEXT NOT NULL,
    reference TEXT NOT NULL, rule_version TEXT NOT NULL, normalization_version TEXT NOT NULL,
    CHECK((mission_id IS NULL) = (evidence_id IS NULL)),
    UNIQUE(player,week,entitlement), UNIQUE(player,mission_id,evidence_id,rule_version),
    UNIQUE(player,week,tier), FOREIGN KEY(player,week) REFERENCES cycle,
    FOREIGN KEY(player,week,mission_id,evidence_id) REFERENCES evidence_event(player,week,mission_id,id)
);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY, player TEXT NOT NULL, week INTEGER NOT NULL, kind TEXT NOT NULL,
    mission_id INTEGER, at INTEGER NOT NULL, reason TEXT NOT NULL, reference TEXT NOT NULL,
    FOREIGN KEY(player,week) REFERENCES cycle,
    FOREIGN KEY(player,week,mission_id) REFERENCES mission(player,week,id)
);
CREATE TABLE inventory_entitlement (
    player TEXT NOT NULL REFERENCES player, item_id TEXT NOT NULL, acquired_at INTEGER NOT NULL,
    source_reference TEXT NOT NULL, PRIMARY KEY(player,item_id)
);
CREATE INDEX activity_player ON activity(player,id);
CREATE INDEX reward_player ON reward(player,id);
CREATE INDEX reward_week ON reward(player,week,id);
CREATE INDEX mission_player_week ON mission(player,week,id)
"""


def migrate(conn):
    """Call under BEGIN IMMEDIATE. Refuse foreign or newer files before any DDL."""
    from .plan_state import migrate_plan
    from .collection_schema import migrate_collection
    from .legacy_schema import migrate_legacy

    application = conn.execute('PRAGMA application_id').fetchone()[0]
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    if application == APPLICATION_ID and version == VERSION:
        migrate_plan(conn)
        migrate_collection(conn)
        migrate_legacy(conn)
        return
    if application or version or conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise ValueError("此文件不是受支持的 Makina 养成数据库")
    for statement in SCHEMA.split(';'):
        conn.execute(statement)
    for table in ('reward', 'evidence_event', 'crown_milestone'):
        for operation in ('UPDATE', 'DELETE'):
            conn.execute(f'CREATE TRIGGER {table}_no_{operation} BEFORE {operation} ON {table} '
                         "BEGIN SELECT RAISE(ABORT,'immutable Makina history'); END")
    conn.execute(f'PRAGMA application_id={APPLICATION_ID}')
    conn.execute(f'PRAGMA user_version={VERSION}')
    migrate_plan(conn)
    migrate_collection(conn)
    migrate_legacy(conn)
