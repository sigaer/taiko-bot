"""Additive MAKI v1 extension. Baseline and milestone grants are permanent."""


def migrate_legacy(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS legacy_profile (
        player TEXT PRIMARY KEY REFERENCES player,
        baseline_kind TEXT NOT NULL CHECK(baseline_kind IN (
            'first_makina_observation','makina_first_publication','r1_3_adoption')),
        baseline_at INTEGER NOT NULL,
        baseline TEXT NOT NULL,
        latest TEXT NOT NULL,
        rule_version TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS legacy_milestone (
        player TEXT NOT NULL REFERENCES player,
        milestone_id TEXT NOT NULL,
        unlocked_at INTEGER NOT NULL,
        rule_version TEXT NOT NULL,
        source_publication TEXT NOT NULL,
        source_fingerprint TEXT NOT NULL,
        metric_value INTEGER NOT NULL CHECK(metric_value>=0),
        source_reference TEXT NOT NULL,
        PRIMARY KEY(player,milestone_id))""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS legacy_profile_no_baseline_update
        BEFORE UPDATE OF player,baseline_kind,baseline_at,baseline ON legacy_profile
        BEGIN SELECT RAISE(ABORT,'immutable Legacy baseline'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS legacy_profile_no_DELETE BEFORE DELETE ON legacy_profile
        BEGIN SELECT RAISE(ABORT,'permanent Legacy profile'); END""")
    for operation in ('UPDATE', 'DELETE'):
        conn.execute(f'CREATE TRIGGER IF NOT EXISTS legacy_milestone_no_{operation} '
                     f'BEFORE {operation} ON legacy_milestone '
                     "BEGIN SELECT RAISE(ABORT,'immutable Legacy milestone'); END")
