"""Wave 4 maintenance operations. Only reached via the scoped Wave 3 controller."""

from contextlib import closing
import hashlib
import io
from pathlib import Path
import secrets
import subprocess
from wave3 import HERE, RUN as LIVE, admin, require
from wave3_verify import verify_grants, DOMAINS
from wave3_gate import HBA
from da2.ops.access import BUDGET

DB = "taiko_da2_wave4"
RUN = "e417d258-bd3e-47da-8b61-2bb15e43e03b"
BASE = Path("/opt/taiko-da2/wave4-1214")
CLOSED = (HERE / "production/pg_hba.bootstrap").read_bytes()
BIN = "/opt/taiko-pg/16.16/bin/"
SECRET = Path("/run/taiko-da2-wave4/password")
ROLES = ["taiko_" + s for s in BUDGET]


def trial_scope(wave5):
    if wave5:
        from wave5 import DB as db, RUN as run, SECRET as secret

        return db, run, secret, "wave5"
    return DB, RUN, SECRET, "wave4"


def create(live, *, wave5=False):
    db, run, _, label = trial_scope(wave5)
    with live, live.cursor() as cur:
        cur.execute("SELECT datname FROM pg_database WHERE datname=%s", (db,))
        exists = cur.fetchone()
    if not exists:
        live.autocommit = True
        try:
            with live.cursor() as cur:
                cur.execute(f"CREATE DATABASE {db} TEMPLATE template0")
                cur.execute(f"REVOKE ALL ON DATABASE {db} FROM PUBLIC")
                cur.execute(f"COMMENT ON DATABASE {db} IS %s", (label + "/" + run,))
        finally:
            live.autocommit = False
    with closing(admin(isolated=True, wave5=wave5)) as qa, qa, qa.cursor() as cur:
        marker(cur, wave5=wave5)
        cur.execute("SELECT to_regnamespace('da2_endpoint')")
        if cur.fetchone()[0]:
            return
        args = ["-h", "/run/taiko-da2-pg", "-p", "55432", "-U", "taiko_db_admin", "-w"]

        def cmd(name, options, stdin=None):
            return subprocess.run(
                ["/usr/sbin/runuser", "-u", "taiko-pg", "--", BIN + name, *args, *options],
                cwd="/",
                input=stdin,
                stdout=subprocess.PIPE,
                check=True,
            ).stdout

        ddl = cmd("pg_dump", ["--schema-only", "--no-comments", "-d", "taiko_da2"])
        cmd("psql", ["-X", "--single-transaction", "-v", "ON_ERROR_STOP=1", "-d", db], ddl)
        print("schema only", hashlib.sha256(ddl).hexdigest())


def marker(cur, *, wave5=False):
    db, run, _, label = trial_scope(wave5)
    cur.execute("""SELECT current_database(),shobj_description(oid,'pg_database') FROM pg_database
        WHERE datname=current_database()""")
    require(cur.fetchone() == (db, label + "/" + run))


def seed(live, qa, *, wave5=False):
    db, run, secret, label = trial_scope(wave5)
    with qa, qa.cursor() as c:
        marker(c, wave5=wave5)
        c.execute("SELECT login,run_id FROM da2_endpoint.business_grant")
        prior = dict(c)
        if prior:
            require(prior == {r: run for r in ROLES})
            return
    with live, live.cursor() as src, qa, qa.cursor() as c:
        src.execute("SET TRANSACTION READ ONLY")

        def copy(table, history=False):
            buf = io.BytesIO()
            if history:
                src.copy_expert(f"COPY {table} TO STDOUT (FORMAT binary)", buf)
            else:
                src.execute(f"SELECT * FROM {table} LIMIT 0")
                names = [f.name for f in src.description]
                require(names[0] == "run_id" and all(n.isidentifier() for n in names))
                columns = ",".join('"' + n + '"' for n in names[1:])
                src.copy_expert(
                    f"""COPY (SELECT '{run}'::uuid,{columns} FROM {table}
                    WHERE run_id='{LIVE}') TO STDOUT (FORMAT binary)""",
                    buf,
                )
            buf.seek(0)
            c.copy_expert(f"COPY {table} FROM STDIN (FORMAT binary)", buf)

        for d in DOMAINS:
            copy(d + ".schema_history", True)
            c.execute(
                f"""INSERT INTO {d}.migration_run(run_id,source_system,source_snapshot,mapping_version,schema_version)
            SELECT %s,'runtime',%s,'business-1',max(version) FROM {d}.schema_history""",
                (run, run),
            )
            c.execute(
                f"""INSERT INTO {d}.partition(run_id,partition_key,expected_count,expected_hash,actual_hash,status)
            VALUES(%s,'runtime',0,'runtime','runtime','verified')""",
                (run,),
            )
        for table in (
            "catalog.release",
            "catalog.dataset",
            "catalog.item",
            "catalog.song_alias",
            "catalog.growth_model",
            "catalog.rating_model",
            "catalog.rating_parameter",
            "growth.rule_config",
            "control.recommendation",
            "control.job_schedule",
            "control.sync_target",
            "compute.input_revision",
            "compute.input_row",
        ):
            copy(table)
        for role in ROLES:
            c.execute(f"GRANT CONNECT ON DATABASE {db} TO {role}")
            c.execute("INSERT INTO da2_endpoint.business_grant VALUES(%s,%s,now())", (role, run))
        secret.parent.mkdir(mode=0o700, exist_ok=True)
        require(
            secret.parent.resolve() == secret.parent
            and secret.parent.stat().st_uid == 0
            and not secret.parent.stat().st_mode & 0o077
        )
        if not secret.exists():
            with secret.open("xb") as out:
                out.write(secrets.token_hex(32).encode())
        for uid, role in [(55001, "user")] if wave5 else [(44001, "user"), (44002, "moderator")]:
            salt = secrets.token_hex(16)
            value = hashlib.scrypt(
                secret.read_bytes() if role == "user" else secrets.token_bytes(32),
                salt=salt.encode(),
                n=16384,
                r=8,
                p=1,
            )
            c.execute(
                """INSERT INTO identity.web_user_accounts
                (run_id,partition_key,id,username,email,password_hash,email_verified,created_at,updated_at)
                VALUES(%s,'runtime',%s,%s,%s,%s,1,now(),now())""",
                (
                    run,
                    uid,
                    label + "_" + role,
                    label + "_" + role + "@example.invalid",
                    salt + ":" + value.hex(),
                ),
            )
            c.execute(
                """INSERT INTO community.forum_user_profiles(run_id,partition_key,user_id,role,record_history_enabled)
                VALUES(%s,'runtime',%s,%s,true)""",
                (run, uid, role),
            )
        if wave5:
            c.execute(
                """INSERT INTO community.forum_sections(run_id,partition_key,id,slug,name,sort_order)
                      VALUES(%s,'runtime',55001,'wave5','Wave5',1)""",
                (run,),
            )
            c.execute(
                """INSERT INTO control.switch_source(run_id,source_run,partition_key,digest)
                VALUES(%s,%s,'runtime',encode(sha256('[]'::bytea),'hex'))""",
                (run, run),
            )
            return
        c.execute(
            """INSERT INTO community.forum_sections(run_id,partition_key,id,slug,name,sort_order)
                  VALUES(%s,'runtime',44001,'wave4','Wave4',1)""",
            (run,),
        )
        c.execute(
            """INSERT INTO ugc.ugc_charts(run_id,partition_key,chart_id,song_id,difficulty_code,source_key,catalog_revision,status)
                   SELECT run_id,'runtime',44001,2,4,'wave4/2/4',revision,'active' FROM catalog.release WHERE run_id=%s""",
            (run,),
        )
        print("isolated identities, public catalog and rule inputs ready")


def execute(live, step, apply):
    require(HBA.read_bytes() == CLOSED and not HBA.is_symlink())
    with live, live.cursor() as cur:
        verify_grants(cur)
        cur.execute("SELECT pg_try_advisory_lock(200214)")
        require(cur.fetchone() == (True,))
        cur.execute("SELECT count(*) FROM da2_endpoint.business_grant WHERE run_id=%s", (RUN,))
        require(cur.fetchone() == (0,))
    print("wave4", DB, RUN, step, "apply" if apply else "dry-run")
    if step == "init":
        if apply:
            create(live)
            with closing(admin(isolated=True)) as qa:
                seed(live, qa)
        return
    with closing(admin(isolated=True)) as qa:
        with qa, qa.cursor() as cur:
            marker(cur)
            cur.execute("SELECT login,run_id FROM da2_endpoint.business_grant")
            require(dict(cur) == {r: RUN for r in ROLES})
            if step == "seal":
                from wave4_verify import finish, retire_password

                finish(cur, apply)
            else:
                cur.execute(
                    """SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)
                  AND has_database_privilege(oid,current_database(),'CONNECT')""",
                    (ROLES,),
                )
                require(cur.fetchone() == (len(ROLES),))
            if step == "contracts":
                ddl = (HERE / "production/wave4.sql").read_text()
                ddl += "\n" + (HERE / "production/delivery_receipt.sql").read_text()
                if apply:
                    cur.execute(ddl)
                return
        if step == "seal":
            if apply:
                retire_password()
            return
        from wave4_gate import run

        run(live, qa, step, apply)
