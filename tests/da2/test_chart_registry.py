"""Catalog publication and chart feedback share a stable, region-independent ID."""
import os
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires a disposable DA2 laboratory')


@pytest.fixture
def registry(monkeypatch):
    from da2.db import laboratory
    from da2.slim.install import SQL
    from private_runtime import scratch_database

    with scratch_database() as name:
        monkeypatch.setenv('DA2_TEST_DB', name)
        with laboratory() as conn, conn.cursor() as cur:
            conn.autocommit = True
            cur.execute("""
                DO $$ BEGIN
                  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='taiko_worker') THEN CREATE ROLE taiko_worker; END IF;
                  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='da2_catalog_app') THEN CREATE ROLE da2_catalog_app; END IF;
                END $$;
                GRANT da2_catalog_app TO taiko_worker;
                CREATE SCHEMA catalog;
                GRANT USAGE ON SCHEMA catalog TO da2_catalog_app;
                CREATE SCHEMA da2_slim;
                CREATE SCHEMA da2_endpoint;
                CREATE SCHEMA ugc;
                CREATE TABLE da2_endpoint.business_grant(login text PRIMARY KEY, run_id uuid);
                CREATE FUNCTION da2_endpoint.authorized_run() RETURNS uuid LANGUAGE sql AS $$
                    SELECT run_id FROM da2_endpoint.business_grant WHERE login=session_user
                $$;
                CREATE TABLE da2_slim.song(id bigint PRIMARY KEY,extra jsonb);
                CREATE TABLE da2_slim.chart(song_id bigint, course smallint, side text, stars smallint, extra jsonb,
                                            UNIQUE(song_id,course,side));
                CREATE TABLE ugc.ugc_charts(
                    run_id uuid NOT NULL,partition_key text,chart_id bigint,song_id integer,difficulty_code smallint,
                    source_key text,catalog_revision text,status text,created_at timestamptz,updated_at timestamptz,
                    PRIMARY KEY(run_id,chart_id), UNIQUE(run_id,source_key));
                CREATE TABLE ugc.votes(run_id uuid,chart_id bigint,value smallint,
                                       FOREIGN KEY(run_id,chart_id) REFERENCES ugc.ugc_charts);
            """)
            run = str(uuid4())
            cur.execute("INSERT INTO da2_endpoint.business_grant VALUES('taiko_worker',%s)", (run,))
            cur.execute((SQL / 'chart_registry.sql').read_text(encoding='utf-8'))
            yield cur, run


def publish(cur, run):
    cur.execute("SET SESSION AUTHORIZATION taiko_worker; SET ROLE da2_catalog_app")
    try:
        cur.execute("SELECT set_config('taiko.run_id',%s,false)", (run,))
        cur.execute("SELECT catalog.append_chart_registry()")
        return cur.fetchone()[0]
    finally:
        cur.execute("RESET ROLE; RESET SESSION AUTHORIZATION")


def test_relisting_and_removal_keep_votes_and_do_not_churn_unrelated_charts(registry):
    cur, run = registry
    other = str(uuid4())
    cur.execute("""
        INSERT INTO da2_slim.song VALUES (1425,'{"shelf_status":1}'), (100001,'{"shelf_status":2}');
        INSERT INTO da2_slim.chart VALUES
          (1425,4,'single',9,'{}'),(1425,5,'single',9,'{}'),(1425,4,'p1',8,'{}'),
          (1425,1,'single',3,'{"catalog_active":false}'),(100001,3,'single',6,'{}');
        INSERT INTO ugc.ugc_charts VALUES
          (%s,'old',42,1425,4,'taiko:1425:4','old','inactive',now(),now()),
          (%s,'old',42,1425,4,'taiko:1425:4','old','inactive',now(),now());
        INSERT INTO ugc.votes VALUES(%s,42,1)
    """, (run, other, run))

    def rows():
        cur.execute("""SELECT source_key,status,chart_id,catalog_revision,updated_at
                       FROM ugc.ugc_charts WHERE run_id=%s""", (run,))
        return {key: values for key, *values in cur}

    assert publish(cur, run) == 2
    before = rows()
    assert before['taiko:100001:3'][0] == 'active'
    cur.execute("""UPDATE da2_slim.song SET extra='{"shelf_status":0,"arcade_availability":{
        "cn":{"status":"available","freshness":"live","levels":{"4":9}}}}' WHERE id=1425""")
    assert publish(cur, run) == 0
    after = rows()
    assert after['taiko:1425:4'][:2] == ['active', 42]
    assert after['taiko:1425:4'][2] != 'old'
    assert after['taiko:1425:5'] == before['taiko:1425:5']
    assert after['taiko:100001:3'] == before['taiko:100001:3']
    assert publish(cur, run) == 0 and rows() == after
    cur.execute("UPDATE da2_slim.song SET extra='{\"shelf_status\":1}' WHERE id=1425")
    assert publish(cur, run) == 0 and rows()['taiko:1425:4'][:2] == ['inactive', 42]
    cur.execute("SELECT status,catalog_revision FROM ugc.ugc_charts WHERE run_id=%s", (other,))
    assert cur.fetchall() == [('inactive', 'old')]
    cur.execute("SELECT chart_id,value FROM ugc.votes WHERE run_id=%s", (run,))
    assert cur.fetchall() == [(42, 1)]


def test_overseas_exact_course_and_evidence(registry):
    from psycopg2.extras import Json

    cur, run = registry
    base = dict(source='https://taiko.wiki/api/song', status='available_candidate',
                matches=[dict(accepted=True, isDeleted=0, isAsiaBanned=1, isKrBanned=1)],
                snapshot_sha256='a' * 64, freshness='live', levels={'4': 9})
    cases = [
        ({}, 'active'), ({'freshness': 'cache'}, 'active'),
        ({'matches': dict(accepted=True, isDeleted=0)}, 'inactive'),
        ({'matches': [dict(accepted=False, isDeleted=0)]}, 'inactive'),
        ({'matches': [dict(accepted=True, isDeleted=1)]}, 'inactive'),
        ({'status': 'removed_candidate'}, 'inactive'), ({'source': 'unknown'}, 'inactive'),
        ({'levels': {'5': 9}}, 'inactive'), ({'levels': {'4': 11}}, 'inactive'),
        ({'snapshot_sha256': ''}, 'inactive'), ({'freshness': 'unavailable'}, 'inactive'),
    ]
    for i, (attrs, _) in enumerate(cases, 1):
        cur.execute('INSERT INTO da2_slim.song VALUES(%s,%s)',
                    (i, Json(dict(shelf_status=1, arcade_availability=dict(overseas={**base, **attrs})))))
        cur.execute("INSERT INTO da2_slim.chart VALUES(%s,4,'single',9,'{}')", (i,))
    assert publish(cur, run) == len(cases)
    cur.execute("SELECT status FROM ugc.ugc_charts ORDER BY song_id")
    assert [row[0] for row in cur] == [status for _, status in cases]


def test_withdrawn_course_and_non_catalog_status(registry):
    cur, run = registry
    cur.execute("""
        INSERT INTO da2_slim.song VALUES (1,'{"shelf_status":0}');
        INSERT INTO da2_slim.chart VALUES (1,4,'single',8,'{}'),(1,5,'single',9,'{}');
        INSERT INTO ugc.ugc_charts VALUES (%s,'old',7,1,5,'taiko:1:5','old','retired',now(),now())
    """, (run,))
    assert publish(cur, run) == 1
    cur.execute("""UPDATE da2_slim.chart SET extra='{"catalog_active":false}' WHERE course=4""")
    assert publish(cur, run) == 0
    cur.execute("SELECT difficulty_code,status FROM ugc.ugc_charts ORDER BY difficulty_code")
    assert cur.fetchall() == [(4, 'inactive'), (5, 'retired')]
    cur.execute("UPDATE da2_slim.chart SET extra='{}' WHERE course=4")
    assert publish(cur, run) == 0
    cur.execute("SELECT difficulty_code,status FROM ugc.ugc_charts ORDER BY difficulty_code")
    assert cur.fetchall() == [(4, 'active'), (5, 'retired')]


def test_guard_rejects_cross_run_and_ambiguous_source(registry):
    from psycopg2.errors import RaiseException

    cur, run = registry
    with pytest.raises(RaiseException, match='not a publisher'):
        publish(cur, str(uuid4()))
    cur.execute("INSERT INTO ugc.ugc_charts VALUES(%s,'old',4,1,4,'taiko:2:4','old','inactive',now(),now())", (run,))
    with pytest.raises(RaiseException, match='ambiguous chart key'):
        publish(cur, run)
