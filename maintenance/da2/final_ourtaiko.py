"""Bootstrap exactly one verified, frozen response without an external request."""
from pathlib import Path
import json
from da2.ourtaiko import stage
from final_random import checked
from wave3 import RUN, require

SOURCE = Path('/home/sigaer/taiko/songs/ourtaiko_charts.json')
PIN = '0aad455336ab3d81cd0fef49c16aa18314c1722887b1b0b6570c90b8483d3589'


def publish(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS catalog.ourtaiko_input(
        run_id uuid REFERENCES catalog.release(run_id), digest text CHECK(length(digest)=64),
        charts jsonb NOT NULL CHECK(jsonb_array_length(charts) BETWEEN 1 AND 50000),
        fetched_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(run_id,digest));
        ALTER TABLE catalog.ourtaiko_input ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS visible_input ON catalog.ourtaiko_input;
        CREATE POLICY visible_input ON catalog.ourtaiko_input FOR SELECT TO da2_catalog_app
        USING(run_id=da2_endpoint.authorized_run());
        DROP POLICY IF EXISTS collect_input ON catalog.ourtaiko_input;
        CREATE POLICY collect_input ON catalog.ourtaiko_input FOR INSERT TO da2_catalog_app
        WITH CHECK(run_id=da2_endpoint.authorized_run() AND session_user='taiko_worker');
        GRANT SELECT,INSERT(run_id,digest,charts) ON catalog.ourtaiko_input TO da2_catalog_app""")
    cur.execute("SELECT count(*) FROM catalog.ourtaiko_input WHERE run_id=%s", (RUN,))
    if cur.fetchone() == (0,):
        rows = json.loads(checked(SOURCE, PIN))
        require(len(rows) == 2993)
        print("OurTaiko verified API input", len(rows), stage(cur, RUN, rows))
