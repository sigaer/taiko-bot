"""A merged account records its dependency receipt without a new observation.

PostgreSQL cannot infer the type of a bare string literal passed to to_jsonb, so this needs
a real server: set DA2_SLIM_TEST_DSN to a disposable cluster (see test_slim_backfill.py).
"""

from test_slim_backfill import database, pytestmark  # noqa: F401


def receipt(cur, source_id):
    cur.execute(
        """SELECT payload#>>'{origin,dependency_hash}' FROM da2_slim.score_snapshot p
           JOIN da2_slim.score_source s ON s.id=p.source_id AND s.last_snapshot_key=p.snapshot_key
           WHERE s.id=%s""",
        (source_id,),
    )
    return cur.fetchone()[0]


def test_dependency_receipt_is_set_replaced_and_removed(database):  # noqa: F811
    from da2.slim import migrate, repository as slim
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate.migrate(conn, run)
    source_id = fixture.ORDINARY
    with conn, conn.cursor() as cur:
        assert receipt(cur, source_id) is None
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot")
        snapshots = cur.fetchone()
        for value in ("a" * 64, "b" * 64, None):
            slim.set_dependency_hash(cur, source_id, value)
            assert receipt(cur, source_id) == value
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot")
        assert cur.fetchone() == snapshots
