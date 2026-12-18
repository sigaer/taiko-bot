"""Final private browser and service gate. Never grants access to the production database."""

from contextlib import closing
from pathlib import Path
from wave3 import admin, require, HERE
from wave3_verify import verify_grants
from wave3_gate import HBA
from wave4 import CLOSED, ROLES, marker, seed, create
from wave4_gate import run

RUN = "b19487b5-992e-466c-8851-c7fab839db21"
DB = "taiko_da2_wave5"
SECRET = Path("/run/taiko-da2-wave5/password")
BASE = Path("/opt/taiko-da2/wave5-1214")
STEPS = {
    "w5-auth": "viewer",
    "w5-site": "viewer",
    "w5-sample": "viewer",
    "w5-timer": "timer",
    "w5-worker": "worker",
    "w5-sync": "sync",
    "w5-jobs": "worker",
    "w5-resident": "worker",
    "w5-loop-worker": "worker",
    "w5-loop-timer": "timer",
}


def execute(live, step, apply):
    require(
        step
        in {
            "w5-auth",
            "w5-sample",
            "w5-site",
            "w5-jobs",
            "w5-resident",
            "readiness",
            "init",
            "seal",
            "catalog",
            "public",
        }
        and not HBA.is_symlink()
        and HBA.read_bytes() == CLOSED
    )
    with live, live.cursor() as cur:
        verify_grants(cur)
        cur.execute("SELECT pg_try_advisory_lock(200214)")
        require(cur.fetchone() == (True,))
        cur.execute("SELECT count(*) FROM da2_endpoint.business_grant WHERE run_id=%s", (RUN,))
        require(cur.fetchone() == (0,))
    print("wave5", DB, RUN, step, "apply" if apply else "dry-run")
    if step == "readiness":
        require(not apply)
        from wave5_catalog import readiness

        return readiness(live)
    if step == "init":
        if apply:
            create(live, wave5=True)
            with closing(admin(isolated=True, wave5=True)) as qa:
                seed(live, qa, wave5=True)
        return
    with closing(admin(isolated=True, wave5=True)) as qa:
        with qa, qa.cursor() as cur:
            marker(cur, wave5=True)
            cur.execute("SELECT login,run_id FROM da2_endpoint.business_grant")
            require(dict(cur) == {r: RUN for r in ROLES})
            if step != "seal":
                cur.execute(
                    """SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)
                           AND has_database_privilege(oid,current_database(),'CONNECT')""",
                    (ROLES,),
                )
                require(cur.fetchone() == (len(ROLES),))
            elif apply:
                cur.execute(
                    """INSERT INTO identity.session_revocation(run_id,session_hash)
                    SELECT run_id,session_hash FROM identity.live_session WHERE run_id=%s AND user_id=55001
                    ON CONFLICT DO NOTHING""",
                    (RUN,),
                )
                print("retired interrupted browser sessions", cur.rowcount)
                cur.execute("SELECT count(*) FROM identity.live_session")
                require(cur.fetchone() == (0,))
                for role in ROLES:
                    cur.execute(f"REVOKE CONNECT ON DATABASE {DB} FROM {role}")
            if step == "public":
                from wave5_catalog import prepare_public

                prepare_public(cur, RUN, apply)
                return
            if step == "catalog":
                publish(cur, apply)
                return
        if step == "seal":
            if apply and SECRET.exists():
                require(
                    SECRET.resolve() == SECRET
                    and SECRET.stat().st_uid == 0
                    and SECRET.stat().st_nlink == 1
                    and SECRET.stat().st_size == 64
                )
                SECRET.unlink()
            return
        if step == "w5-sample" and apply:
            from wave5_assets import sample

            with sample(SECRET.parent) as folder:
                run(live, qa, step, apply, wave5=True, asset=folder)
        else:
            run(live, qa, step, apply, wave5=True)


def publish(cur, apply):
    import hashlib, json, subprocess

    src = Path("/home/sigaer/taiko")
    digest = hashlib.sha256((src / "songs/song_data.json").read_bytes()).hexdigest()
    cur.execute("SELECT digest FROM catalog.dataset WHERE run_id=%s AND name='song_data.json'", (RUN,))
    require(cur.fetchone() == (digest,))
    if not apply:
        return
    command = [
        "/opt/taiko-bot/current/bin/python",
        "-IB",
        str(HERE / "wave5_progress.py"),
        "--scope",
        "taiko-full",
        "--apply",
    ]
    data = subprocess.run(
        command,
        env={"PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1"},
        cwd=src,
        timeout=180,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    require(len(data) < 1024 * 1024)
    options = json.loads(data)
    require(
        options["stars"] and options["pages"]["star"] and options["constants"]["pass"] and options["dani"]
    )
    checksum = hashlib.sha256(data).hexdigest()
    cur.execute(
        """INSERT INTO catalog.dataset(run_id,name,digest,byte_size,row_count,original_bytes)
        VALUES(%s,'progress-options-v1',%s,%s,1,%s) ON CONFLICT DO NOTHING""",
        (RUN, checksum, len(data), data),
    )
    cur.execute(
        """INSERT INTO catalog.item(run_id,name,ordinal,attributes)
        VALUES(%s,'progress-options-v1',0,%s::jsonb) ON CONFLICT DO NOTHING""",
        (RUN, data.decode()),
    )
    cur.execute(
        """SELECT digest,attributes=%s::jsonb FROM catalog.dataset JOIN catalog.item USING(run_id,name)
        WHERE run_id=%s AND name='progress-options-v1'""",
        (data.decode(), RUN),
    )
    require(cur.fetchall() == [(checksum, True)])
    cur.execute((HERE / "production/wave5_support.sql").read_text())
    print("catalog", digest, "progress projection", checksum, "support reads scoped")


def jobs(qa):
    import subprocess, time
    from wave3_gate import command

    children = []
    try:
        for name in ("timer", "worker"):
            children.append(subprocess.Popen(command(name, case="w5-" + name), stderr=subprocess.DEVNULL))
        time.sleep(4)
        require(all(p.poll() is None for p in children))
        source = subprocess.run(command("sync", case="w5-sync"), stderr=subprocess.DEVNULL)
        require(source.returncode == 0)
    finally:
        codes = [p.wait() for p in children]
    require(codes == [0, 0])
    with qa, qa.cursor() as cur:
        cur.execute("""SELECT count(*) FROM score.outbox s JOIN portfolio.inbox i USING(operation_id,aggregate_id,sequence,digest)
         JOIN portfolio.outbox o USING(operation_id,aggregate_id,sequence,digest,effect_ref)
         WHERE s.status='delivered' AND o.status='delivered' AND i.producer='score' AND s.kind='score.published'
         AND o.kind='portfolio.observe'""")
        require(cur.fetchone() == (2,))
        cur.execute("SELECT (SELECT count(*) FROM growth.reward),(SELECT count(*) FROM growth.purchase)")
        require(cur.fetchone() == (0, 0))
        print("paired internal delivery 2 external sends 0 reward 0 purchase 0")
    return source


def resident():
    import subprocess
    from wave3_gate import command

    children = []
    try:
        for name in ("timer", "worker"):
            children.append(
                subprocess.Popen(command(name, case="w5-loop-" + name), stderr=subprocess.DEVNULL)
            )
    finally:
        codes = [p.wait() for p in children]
    require(codes == [0, 0])
    return subprocess.CompletedProcess(["resident"], 0)
