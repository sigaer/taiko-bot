"""New DA2 catalog storage for the shared non-song datasets.

The six-table score/song model keeps its own schema.  This module owns the
replacement catalog namespace for data that used to live in catalog.dataset/
catalog.item and catalog.v2_chart.  Phase 2 moves the shared datasets here so
the active runtime no longer reads the retired JSON projection.
"""

from .db import transaction

SCHEMA = "da2_catalog"
OWNER = "da2_catalog_owner"
APP_ROLES = (
    "da2_catalog_app",
    "da2_catalog_loader",
    "da2_catalog_owner",
    "da2_score_app",
    "da2_score_owner",
)
WRITE_ROLES = ("da2_catalog_app", "da2_catalog_loader", "da2_catalog_owner")


def _check_roles(cur):
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", ([OWNER, *APP_ROLES],))
    present = {row[0] for row in cur}
    if set(APP_ROLES) - present:
        raise ValueError("missing DA2 catalog roles: " + ", ".join(sorted(set(APP_ROLES) - present)))


def install(conn):
    """Install the new shared-catalog namespace and chart constants table."""
    with conn, conn.cursor() as cur:
        _check_roles(cur)
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA} AUTHORIZATION {OWNER}")
        cur.execute(f"SET LOCAL ROLE {OWNER}")
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.chart_constant (
                chart_id bigint PRIMARY KEY,
                sub_constant_1 numeric,
                main_constant numeric,
                sub_constant_2 numeric,
                stamina numeric,
                handspeed numeric,
                burst numeric,
                complex numeric,
                rhythm numeric
            )"""
        )
        cur.execute("RESET ROLE")
        cur.execute(f"GRANT USAGE ON SCHEMA {SCHEMA} TO " + ", ".join(APP_ROLES))
        cur.execute(
            f"GRANT SELECT ON {SCHEMA}.chart_constant TO " + ", ".join(APP_ROLES)
        )
        cur.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {SCHEMA}.chart_constant TO "
            + ", ".join(WRITE_ROLES)
        )
    return True


def migrate_chart_constants(conn, run_id):
    """Backfill chart_constant from the old V2 projection for one release."""
    with conn, conn.cursor() as cur:
        cur.execute(
            f"""INSERT INTO {SCHEMA}.chart_constant
                (chart_id, sub_constant_1, main_constant, sub_constant_2,
                 stamina, handspeed, burst, complex, rhythm)
                SELECT c.id, v.sub_constant_1, v.main_constant, v.sub_constant_2,
                       v.stamina, v.handspeed, v.burst, v.complex, v.rhythm
                  FROM da2_slim.chart c
                  JOIN catalog.v2_chart v
                    ON v.run_id=%s AND v.song_id=c.song_id
                   AND v.difficulty=CASE c.course
                       WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END
                 WHERE c.side='single' AND c.course IN (3,4,5)
                   AND c.rating_constant IS NOT NULL
                ON CONFLICT (chart_id) DO UPDATE SET
                    sub_constant_1=EXCLUDED.sub_constant_1,
                    main_constant=EXCLUDED.main_constant,
                    sub_constant_2=EXCLUDED.sub_constant_2,
                    stamina=EXCLUDED.stamina,
                    handspeed=EXCLUDED.handspeed,
                    burst=EXCLUDED.burst,
                    complex=EXCLUDED.complex,
                    rhythm=EXCLUDED.rhythm""",
            (run_id,),
        )
        migrated = cur.rowcount
        cur.execute(
            f"""SELECT count(*) FROM da2_slim.chart c
                 JOIN {SCHEMA}.chart_constant k ON k.chart_id=c.id
                WHERE c.side='single' AND c.course IN (3,4,5)
                  AND c.rating_constant IS NOT NULL"""
        )
        total = cur.fetchone()[0]
    return {"migrated": migrated, "total": total}


def write_chart_constants(cursor, song_ids, constants):
    """Replace the V2 constants for the charts of one catalog publication."""
    if not song_ids or constants is None:
        return
    cursor.execute(
        """SELECT id,song_id,course FROM da2_slim.chart
           WHERE side='single' AND song_id=ANY(%s)""",
        (list(song_ids),),
    )
    chart_ids = {(sid, course): chart_id for chart_id, sid, course in cursor}
    desired = {}
    for (sid, course), values in constants.items():
        chart_id = chart_ids.get((sid, course))
        if chart_id is None:
            continue
        desired[chart_id] = (
            chart_id,
            values.get("sub_constant_1"),
            values.get("main_constant"),
            values.get("sub_constant_2"),
            values.get("stamina"),
            values.get("handspeed"),
            values.get("burst"),
            values.get("complex"),
            values.get("rhythm"),
        )
    if desired:
        cursor.executemany(
            f"""INSERT INTO {SCHEMA}.chart_constant
               (chart_id, sub_constant_1, main_constant, sub_constant_2,
                stamina, handspeed, burst, complex, rhythm)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (chart_id) DO UPDATE SET
                 sub_constant_1=EXCLUDED.sub_constant_1,
                 main_constant=EXCLUDED.main_constant,
                 sub_constant_2=EXCLUDED.sub_constant_2,
                 stamina=EXCLUDED.stamina,
                 handspeed=EXCLUDED.handspeed,
                 burst=EXCLUDED.burst,
                 complex=EXCLUDED.complex,
                 rhythm=EXCLUDED.rhythm""",
            list(desired.values()),
        )
    cursor.execute(
        f"""SELECT k.chart_id
             FROM {SCHEMA}.chart_constant k
             JOIN da2_slim.chart c ON c.id=k.chart_id
            WHERE c.song_id=ANY(%s) AND c.side='single'""",
        (list(song_ids),),
    )
    stale = [row[0] for row in cursor if row[0] not in desired]
    if stale:
        cursor.execute(f"DELETE FROM {SCHEMA}.chart_constant WHERE chart_id=ANY(%s)", (stale,))
