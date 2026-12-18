"""Complete the sealed public catalog without running QA initialization."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]), "/opt/taiko-da2/current/lib/python3.11/site-packages"]
from wave3 import admin, RUN, require
from wave3_verify import ENV, verify_grants
from wave5_catalog import PUBLIC
import final_random
import final_ourtaiko
import final_groupmate


DOJO = 'grade_dojo_nijiiro_2026_simple.json'


def pins():
    expected = {name: h for h, name in (line.split("  ") for line in
                (HERE / "wave5_catalog.sha256").read_text().splitlines())}
    expected[DOJO] = '4dedd2f7fbb511e255005f505b983c143c232f3e43ec564b31c24e3190ab66af'
    require(len(expected) == 20)
    return expected


def verify_catalog(cur):
    cur.execute("""SELECT name,CASE WHEN byte_size=length(original_bytes)
            AND digest=encode(sha256(original_bytes),'hex') THEN digest END
            FROM catalog.dataset WHERE run_id=%s""", (RUN,))
    require(dict(cur) == pins())
    cur.execute("""SELECT jsonb_array_length(attributes->'grades') FROM catalog.item
        WHERE name=%s AND run_id=%s AND ordinal=0""", (DOJO,RUN))
    require(cur.fetchone() == (19,))
    print('catalog pinned 20, 2026 grades 19')


def frozen(name):
    root = Path("/home/sigaer/taiko")
    if name == "progress-options-v1":
        command = ["/opt/taiko-bot/current/bin/python", "-IB", str(HERE / "wave5_progress.py"),
                   "--scope", "taiko-full", "--apply"]
        return subprocess.check_output(command, cwd=root, env={"PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1"})
    require(name == DOJO or name in {key + ".json" for key in PUBLIC})
    path = (root if name == "city.json" else root / "songs") / name
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size < 64 * 1024**2)
    return path.read_bytes()


def publish(cur):
    expected = pins()
    cur.execute("SELECT pg_try_advisory_xact_lock(200214)")
    require(cur.fetchone() == (True,))
    verify_grants(cur)
    cur.execute("LOCK TABLE catalog.dataset IN SHARE ROW EXCLUSIVE MODE")
    cur.execute("""SELECT name,digest FROM catalog.dataset WHERE run_id=%s
                AND byte_size=length(original_bytes) AND encode(sha256(original_bytes),'hex')=digest""", (RUN,))
    actual = dict(cur)
    require(len(actual) in (8, 19, 20) and actual.items() <= expected.items())
    require(actual.get("song_data.json") == expected["song_data.json"])
    for name in sorted(expected.keys() - actual.keys()):
        body = frozen(name)
        require(hashlib.sha256(body).hexdigest() == expected[name])
        require(isinstance(json.loads(body), (list, dict)))
        cur.execute("""INSERT INTO catalog.dataset(run_id,name,digest,byte_size,row_count,original_bytes)
            VALUES(%s,%s,%s,%s,1,%s)""", (RUN, name, expected[name], len(body), body))
        cur.execute("""INSERT INTO catalog.item(run_id,name,ordinal,attributes)
            VALUES(%s,%s,0,%s::jsonb)""", (RUN, name, body.decode("utf-8-sig")))
    verify_catalog(cur)
    cur.execute("GRANT SELECT(original_bytes) ON catalog.dataset TO da2_catalog_app")
    cur.execute((HERE / "production/final_support.sql").read_text())
    final_random.publish(cur)
    final_ourtaiko.publish(cur)
    final_groupmate.publish(cur)
    print("catalog verified", len(expected), "added", len(expected) - len(actual))


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    require(sys.flags.isolated and os.getuid() == os.geteuid() == 0)
    require(not any(k.startswith(("PG", "TAIKO_", "DA2_")) for k in os.environ))
    require(Path("/etc/taiko-da2/maintenance").is_file() and ENV.read_text() == "TAIKO_DA2_RUN_ID=" + RUN + "\n")
    import collect
    collect.check()
    with closing(admin()) as conn:
        with conn.cursor() as cur:
            publish(cur)
        if args.apply:
            conn.commit()
        else:
            conn.rollback()
            print("transaction rolled back")


if __name__ == "__main__":
    main()
