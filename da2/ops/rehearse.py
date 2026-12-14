"""New test cluster only, with throwaway SCRAM credentials and no network listeners."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets

import psycopg2
from psycopg2 import sql, extensions

from da2.bootstrap import prepare
from da2.db import laboratory
from .access import BUDGET, Pool, provision


def exercise(admin):
    if not os.environ["CREDENTIALS_DIRECTORY"].startswith("/var/tmp/da2-testkeys."):
        raise ValueError("ephemeral credentials required")
    report = provision(admin)
    for name in BUDGET:
        secret = secrets.token_urlsafe(36)
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / ("da2-" + name)
        with path.open("x") as f:
            f.write(secret)
        with admin, admin.cursor() as cur:
            user = "taiko_" + name
            verifier = extensions.encrypt_password(secret, user, admin, algorithm="scram-sha-256")
            cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(user)), (verifier,))
    observed = denied = 0
    with ExitStack() as stack:
        for name, (size, domains) in BUDGET.items():
            pool = Pool(
                name,
                size,
                host=os.environ["DA2_TEST_SOCKET"],
                port=54932,
                dbname="da2_roles_test",
                passfile="/dev/null",
            )
            (Path(os.environ["CREDENTIALS_DIRECTORY"]) / ("da2-" + name)).unlink()
            stack.callback(pool.pool.closeall)
            for domain in domains:
                with pool.lease(domain) as cur:
                    cur.execute("SELECT current_user,session_user,current_setting('taiko.probe',true)")
                    role, login, probe = cur.fetchone()
                    if (role, login) != (f"da2_{domain}_app", "taiko_" + name) or probe:
                        raise RuntimeError("login or session state mismatch")
                    cur.execute("SET taiko.probe='dirty'")
                    cur.execute(sql.SQL("SELECT count(*) FROM {}.migration_run").format(sql.Identifier(domain)))
                    cur.fetchone()
                    observed += 1
            for forbidden in [
                "da2_score_owner",
                "da2_score_loader",
                "da2_archive_app",
                "da2_score_app" if name == "viewer" else "da2_identity_app",
            ]:
                try:
                    with pool.lease(domains[0]) as cur:
                        cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(forbidden)))
                except psycopg2.errors.InsufficientPrivilege:
                    denied += 1
                else:
                    raise RuntimeError("cross-domain privilege")
            for _ in range(size):
                stack.enter_context(pool.lease(domains[0]))
            try:
                with pool.lease(domains[0], timeout=0):
                    raise RuntimeError("pool limit")
            except TimeoutError:
                pass
        with admin, admin.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_stat_activity WHERE usename LIKE 'taiko_%'")
            count = cur.fetchone()[0]
            if count != report["allocated"]:
                raise RuntimeError("capacity mismatch")
            cur.execute(Path(__file__).with_name("health.sql").read_text())
            metrics = dict(zip([col.name for col in cur.description], cur.fetchone()))
            report.update(
                sessions=count,
                permitted=observed,
                denied=denied,
                saturation_checks=len(BUDGET),
                blocked=metrics["blocked"],
                deadlocks=metrics["deadlocks"],
            )
    return report


if __name__ == "__main__":
    if (
        os.environ["DA2_TEST_DB"] != "da2_roles_test"
        or os.environ["DA2_TEST_PORT"] != "54932"
        or not os.environ["DA2_TEST_SOCKET"].startswith("/var/tmp/da2-access.")
    ):
        raise ValueError("private access rehearsal only")
    with laboratory() as conn:
        prepare(conn)
        print(json.dumps(exercise(conn)))
