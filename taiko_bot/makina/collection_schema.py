"""Additive extensions to MAKI v1, applied inside Ledger.transaction."""


def migrate_collection(conn):
    for statement in (
        """CREATE TABLE IF NOT EXISTS achievement_unlock (
            player TEXT NOT NULL REFERENCES player, achievement_id TEXT NOT NULL,
            unlocked_at INTEGER NOT NULL, config_version TEXT NOT NULL,
            source_reference TEXT NOT NULL, legacy_verified INTEGER NOT NULL CHECK(legacy_verified IN (0,1)),
            PRIMARY KEY(player,achievement_id))""",
        """CREATE TABLE IF NOT EXISTS purchase (
            id INTEGER PRIMARY KEY, player TEXT NOT NULL REFERENCES player, item_id TEXT NOT NULL,
            price INTEGER NOT NULL CHECK(price>0), catalog_version TEXT NOT NULL,
            purchased_at INTEGER NOT NULL, source_reference TEXT NOT NULL, UNIQUE(player,item_id))""",
        """CREATE TABLE IF NOT EXISTS equipped_title (
            player TEXT PRIMARY KEY, item_id TEXT NOT NULL,
            FOREIGN KEY(player,item_id) REFERENCES inventory_entitlement(player,item_id))""",
        """CREATE TABLE IF NOT EXISTS purchase_quote (
            player TEXT PRIMARY KEY REFERENCES player, item_id TEXT NOT NULL,
            price INTEGER NOT NULL, catalog_version TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS growth_memory (
            player TEXT NOT NULL REFERENCES player, kind TEXT NOT NULL, occurred_at INTEGER,
            chart TEXT NOT NULL, item_id TEXT NOT NULL, PRIMARY KEY(player,kind))""",
        "CREATE INDEX IF NOT EXISTS purchase_date ON purchase(player,purchased_at)",
        "CREATE INDEX IF NOT EXISTS verified_events ON evidence_event(player,achieved,grade)",
    ):
        conn.execute(statement)
    conn.execute("""CREATE TRIGGER IF NOT EXISTS growth_memory_no_DELETE BEFORE DELETE ON growth_memory
                 BEGIN SELECT RAISE(ABORT,'permanent Makina memory'); END""")
    for table in ('achievement_unlock', 'purchase', 'inventory_entitlement'):
        for op in ('UPDATE', 'DELETE'):
            conn.execute(f'CREATE TRIGGER IF NOT EXISTS {table}_no_{op} BEFORE {op} ON {table} '
                        "BEGIN SELECT RAISE(ABORT,'immutable Makina collection'); END")
