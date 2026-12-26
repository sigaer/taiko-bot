"""Exercise the new growth policies under each service login on the temporary cluster."""
from contextlib import contextmanager
import os
from unittest.mock import patch

import psycopg2
from psycopg2 import errors
import pytest

from da2.db import transaction
from da2.ops.access import BUDGET, Pool
from da2.ops.growth_upgrade import TABLES


class Revert(Exception):
    pass


@contextmanager
def rejected(cur, reason=errors.InsufficientPrivilege):
    cur.execute("SAVEPOINT expect_error")
    with pytest.raises(reason):
        yield
    cur.execute("ROLLBACK TO SAVEPOINT expect_error")
    cur.execute("RELEASE SAVEPOINT expect_error")


# Every pinned negative check has an actual row on the other run, with the
# same player ID. A foreign-run row may never be visible by switching a GUC.
MARKERS = {
    "makina_goal_hint": "('10001','[]',%s)",
    "makina_visit": "(-5,'10001','qa',1,'visit','home','','','',NULL,'{}',%s)",
    "makina_visit_event": "('10001','qa-event','qa',%s)",
    "makina_setting": "('10001','qa','other',1,%s)",
    "equipped_item": "('10001','frame','other-item',%s)",
    "personal_memory": "('10001','qa',1,'play','',1,NULL,NULL,NULL,'{}',1,1,1,NULL,%s)",
    "practice_checklist": "('10001','qa',1,NULL,'free','self',1,%s)",
    "makina_review": "('10001','week',1,2,'qa','{}',1,1,1,%s)",
    "makina_send_intent": "('10001','qa','attempt',1,'sending',%s)",
    "makina_progress": "('10001','week','qa','{}',%s)",
}


def schema_checks(cur):
    for table in TABLES:
        modes = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES")
        cur.execute("""SELECT p FROM unnest(%s) p
                       WHERE has_table_privilege('da2_growth_app', %s, p)""", (list(modes), "growth." + table))
        writable = 2 if table in ("makina_visit", "makina_visit_event") else 3 if table == "makina_goal_hint" else 4
        assert {row[0] for row in cur} == set(modes[:writable])
        cur.execute("""SELECT rolname FROM pg_roles WHERE rolname LIKE 'da2_%%_app'
                       AND rolname <> 'da2_growth_app' AND has_table_privilege(rolname,%s,
                       'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')""", ("growth." + table,))
        assert not cur.fetchall()
    cur.execute("""SELECT has_sequence_privilege('da2_growth_app','growth.makina_visit_id_seq','USAGE'),
                          has_sequence_privilege('da2_growth_app','growth.makina_visit_id_seq','UPDATE')""")
    assert cur.fetchone() == (True, False)


def constraints(cur):
    with rejected(cur, errors.UniqueViolation):
        cur.execute("""INSERT INTO growth.makina_visit(player,request_key,delivered_at,page)
                       SELECT player,request_key,delivered_at,page FROM growth.makina_visit LIMIT 1""")
    with rejected(cur, errors.ForeignKeyViolation):
        cur.execute("INSERT INTO growth.makina_visit_event VALUES('10001','orphan','absent')")
    with rejected(cur, errors.ForeignKeyViolation):
        cur.execute("INSERT INTO growth.equipped_item VALUES('10001','missing','missing')")
    with rejected(cur, errors.CheckViolation):
        cur.execute("INSERT INTO growth.makina_send_intent VALUES('10001','bad','bad',1,'released')")
    with rejected(cur, errors.CheckViolation):
        cur.execute("INSERT INTO growth.makina_progress VALUES('10001','fake','bad','{}')")
    with rejected(cur, errors.CheckViolation):
        cur.execute("INSERT INTO growth.practice_checklist VALUES('10001','qa',1,NULL,'bad','self',1)")
    with rejected(cur, errors.CheckViolation):
        cur.execute("INSERT INTO growth.makina_review VALUES('10001','week',2,1,'qa','{}',1,1,1)")
    with rejected(cur, errors.CheckViolation):
        cur.execute("INSERT INTO growth.personal_memory VALUES('10001','qa',0,'play','',1,NULL,NULL,NULL,'{}',1,1,1)")
    for table in ("makina_visit", "makina_visit_event", "reward", "evidence_event", "crown_milestone"):
        with rejected(cur):
            cur.execute(f"DELETE FROM growth.{table}")
        with rejected(cur):
            cur.execute(f"UPDATE growth.{table} SET player=player")
    cur.execute("INSERT INTO growth.makina_setting VALUES('10001','qa.write','yes',1)")
    cur.execute("UPDATE growth.makina_setting SET value='ok' WHERE name='qa.write'")
    assert cur.rowcount == 1
    cur.execute("DELETE FROM growth.makina_setting WHERE name='qa.write' RETURNING value")
    assert cur.fetchone() == ("ok",)


def reject_old(daemon, pin, run, version):
    """A matching runtime and history can both be too old for these binaries."""
    with patch.dict(os.environ, TAIKO_DA2_MODE="production", TAIKO_DA2_RUN_ID=run, TAIKO_DA2_SERVICE="bot",
                    TAIKO_DA2_SYSTEM_ID=pin, TAIKO_DA2_INTERNAL_RUN=run, HOST="127.0.0.1"):
        pool = Pool("bot", 1, host=daemon.SOCKET, port=daemon.PORT, dbname=daemon.DATABASE,
                    options="-c timezone=UTC")
        try:
            with pool.connection("growth") as conn:
                with transaction(conn, "growth") as cur:
                    cur.execute("SELECT r.schema_version,(SELECT MAX(version) FROM growth.schema_history) "
                                "FROM growth.migration_run r WHERE run_id=%s", (run,))
                    assert cur.fetchone() == (version, version)
                for write in (False, True):
                    with pytest.raises(ValueError, match="inactive or partial run"), transaction(conn, "growth") as cur:
                        daemon.validate(cur, "growth", write=write)
        finally:
            pool.pool.closeall()
    print("Candidate rejected old matching runtime and schema", version)


def invalid_identity(admin, conn, production, run, other):
    # Exercise validation on a fresh backend, before its identity is cached.
    with patch.dict(os.environ, TAIKO_DA2_SYSTEM_ID="0"), \
            pytest.raises(ValueError, match="unexpected service identity"), transaction(conn, "growth") as cur:
        production.validate(cur, "growth")
    with patch.dict(os.environ, TAIKO_DA2_RUN_ID=other), \
            pytest.raises(ValueError, match="inactive or partial run"), transaction(conn, "growth") as cur:
        production.validate(cur, "growth")

    def version(before, after):
        with admin() as operator, operator.cursor() as cur:
            cur.execute("UPDATE growth.migration_run SET schema_version=%s WHERE run_id=%s AND schema_version=%s",
                        (after, run, before))
            assert cur.rowcount == 1
            operator.commit()

    with transaction(conn, "growth") as cur:
        production.validate(cur, "growth")
    version(10, 5)
    try:
        with pytest.raises(ValueError, match="inactive or partial run"), transaction(conn, "growth") as cur:
            production.validate(cur, "growth", write=True)
    finally:
        version(5, 10)
    print("Rejected wrong system, foreign business grant and stale runtime")


def verify(admin, production, pin, run, other):
    assert set(TABLES) == set(MARKERS)
    with admin() as conn, conn.cursor() as cur:
        schema_checks(cur)
        cur.execute("INSERT INTO growth.inventory_entitlement VALUES('10001','other-item',1,'qa',%s)", (other,))
        for name, values in MARKERS.items():
            cur.execute(f"INSERT INTO growth.{name} VALUES" + values, (other,))
        conn.commit()
    permitted, denied = [], []
    for service, (_, domains) in BUDGET.items():
        pool = Pool(service, 1, host=production.SOCKET, port=production.PORT, dbname=production.DATABASE,
                    options="-c timezone=UTC")
        try:
            with pool.connection(domains[0]) as conn:
                for role in ("owner", "loader"):
                    with pytest.raises(errors.InsufficientPrivilege), conn, conn.cursor() as cur:
                        cur.execute(f"SET LOCAL ROLE da2_growth_{role}")
                if "growth" not in domains:
                    with pytest.raises(errors.InsufficientPrivilege), conn, conn.cursor() as cur:
                        cur.execute("SET LOCAL ROLE da2_growth_app")
                    denied.append(service)
                    continue
                os.environ.update(TAIKO_DA2_MODE="production", TAIKO_DA2_RUN_ID=run, TAIKO_DA2_SERVICE=service,
                                  TAIKO_DA2_SYSTEM_ID=pin, TAIKO_DA2_INTERNAL_RUN=run, HOST="127.0.0.1")
                if service == "bot":
                    invalid_identity(admin, conn, production, run, other)
                with pytest.raises(Revert), transaction(conn, "growth") as cur:
                    production.validate(cur, "growth", write=True)
                    cur.execute("SELECT run_id::text FROM growth.player")
                    assert cur.fetchall() == [(run,)]
                    constraints(cur)
                    cur.execute("SELECT set_config('taiko.run_id',%s,true)", (other,))
                    for table in ("player", *TABLES):
                        cur.execute(f"SELECT 1 FROM growth.{table}")
                        assert not cur.fetchall()
                    for table, values in MARKERS.items():
                        with rejected(cur):
                            cur.execute(f"INSERT INTO growth.{table} VALUES" + values, (other,))
                    raise Revert()
                permitted.append(service)
        finally:
            pool.pool.closeall()
    assert permitted == ["bot", "worker", "timer"] and denied == ["viewer", "sync"]
    print("Growth allowed", permitted, "denied", denied, "cross-run checks", len(MARKERS) * len(permitted))
