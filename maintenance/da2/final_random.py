"""Publish the deployed Monte Carlo experiment once, inside the pinned catalog transaction."""
import hashlib
import json
from pathlib import Path

from wave3 import RUN, require

MANIFEST = 'c8e62d34c5d18915d2767f60cd03a52443405d229d4938189c52db851291853e'
ROOT = Path('/home/sigaer/taiko-experiments/random-v2-monte-carlo-20261202')
SONGS = Path('/home/sigaer/taiko/songs')
CONSTANTS = '6f74f2d86656998eb2bcf6cd565ee4a6dff814f99dd048e7e81b6a60b560cbc5'
PATHS = 'bd2b3c41aabf395678934fd882cb089507b8e8db21bada3a3378b45aed6f29a6'


def checked(path, digest):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size < 64 * 1024**2)
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest)
    return data


def publish(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS catalog.random_v2(
        run_id uuid PRIMARY KEY REFERENCES catalog.release(run_id),
        manifest bytea NOT NULL, summary bytea NOT NULL, skipped bytea NOT NULL,
        constants_digest text NOT NULL, paths_digest text NOT NULL)""")
    cur.execute("SELECT count(*) FROM catalog.random_v2 WHERE run_id=%s", (RUN,))
    if cur.fetchone() == (0,):
        raw = checked(ROOT / 'manifest.json', MANIFEST)
        doc = json.loads(raw)
        require(doc['audit']['status'] == 'PASS' and doc['status'] == 'complete')
        checked(SONGS / 'catalog_constants.json', CONSTANTS)
        checked(SONGS / 'song_id2tjapath.json', PATHS)
        parts = [checked(ROOT / name, doc['output_files'][name]['sha256'])
                 for name in ('summary.csv', 'skipped.csv')]
        cur.execute("INSERT INTO catalog.random_v2 VALUES(%s,%s,%s,%s,%s,%s)",
                    (RUN, raw, *parts, CONSTANTS, PATHS))
        print("random_v2 published", doc['coverage']['completed_charts'], "skipped", doc['coverage']['skipped_charts'])
    cur.execute("""ALTER TABLE catalog.random_v2 ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS published ON catalog.random_v2;
        CREATE POLICY published ON catalog.random_v2 FOR SELECT TO da2_catalog_app
        USING(run_id=da2_endpoint.authorized_run());
        GRANT SELECT ON catalog.random_v2 TO da2_catalog_app""")
