"""Run the account, practice and scheduler tests against the PG history contracts."""
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def score_contracts():
    from da2.db import SQL, install, laboratory
    from importlib.util import find_spec

    scripts = Path(__file__).resolve().parents[2] / "maintenance/da2/production"
    with laboratory() as conn:
        if find_spec("da2_identity"):
            from da2.bootstrap import prepare
            prepare(conn)
        else:
            for domain in ("score", "principal"):
                install(conn, domain, SQL / f"{domain}.sql")
        if find_spec("da2_identity"):
            # The practice policies and the catalog writer both use the slim model.
            from da2.slim.install import install as install_slim
            from da2.catalog_store import install as install_catalog
            install_slim(conn)
            install_catalog(conn)
            with conn, conn.cursor() as cur:
                cur.execute("INSERT INTO da2_slim.score_source(id,kind,region) VALUES ('10001','real','cn') ON CONFLICT DO NOTHING")
        # Only the lab has one connection owner and a new run for each test.
        with conn, conn.cursor() as cur:
            cur.execute("""
                CREATE SCHEMA IF NOT EXISTS da2_endpoint;
                CREATE OR REPLACE FUNCTION da2_endpoint.authorized_run() RETURNS uuid
                  LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('taiko.run_id',true),'')::uuid $$;
                GRANT USAGE ON SCHEMA da2_endpoint TO da2_score_app,da2_score_owner;
            """)
            cur.execute("GRANT USAGE ON SCHEMA principal TO da2_score_app")
            cur.execute("GRANT SELECT ON principal.bindings,principal.binding_states TO da2_score_app")
        with conn.cursor() as cur:
            conn.autocommit = True
            # The admission procedure also depends on unrelated issuer tables.
            origins = (scripts / "wahlap.sql").read_text().split("CREATE OR REPLACE FUNCTION score.admit_wahlap")[0]
            cur.execute(origins + "COMMIT;")
            for name in ("source_scope", "history", "history_cursor"):
                cur.execute((scripts / f"{name}.sql").read_text())
            cur.execute("""
                GRANT USAGE ON SCHEMA principal TO da2_score_owner;
                GRANT SELECT ON principal.bindings, principal.binding_states TO da2_score_owner;
                ALTER TABLE score.native_origin OWNER TO da2_score_owner;
            """)
            # Map only the lab login, keeping source, ownership and token checks intact.
            for name in ("public", "merged"):
                admission = (scripts / f"{name}.sql").read_text().split("CREATE TABLE IF NOT EXISTS score.credential_nonce")[0]
                cur.execute(admission.replace("'taiko_bot'", "'da2_admin'") + ("COMMIT;" if name == "public" else ""))
