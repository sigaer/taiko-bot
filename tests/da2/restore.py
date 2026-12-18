"""Restore a synthetic QA dump into a *new* database in the private laboratory."""

import os
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

from da2.db import DOMAINS, laboratory


class Digest:
    def __init__(self):
        self.digest = sha256()

    def write(self, payload):
        self.digest.update(payload)


def checks(conn):
    result = {}
    with conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """SELECT n.nspname,c.relname,pg_get_userbyid(c.relowner),c.relacl::text
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind='r' AND n.nspname IN %s ORDER BY 1,2""",
            (DOMAINS,),
        )
        for schema, table, owner, acl in cur.fetchall():
            key = f"{schema}.{table}"
            buf = Digest()
            cur.copy_expert(f"COPY (SELECT * FROM {key} t ORDER BY 1,2,3, t::text) TO STDOUT", buf)
            result[key] = owner, acl, buf.digest.hexdigest()
    return result


def main():
    tools = Path(os.environ["DA2_PG_BIN"])
    from uuid import uuid4

    target = "da2_restore_" + uuid4().hex[:10] + "_test"
    print(target, flush=True)
    with laboratory() as conn:
        expected = checks(conn)
        base = ["-h", os.environ["DA2_TEST_SOCKET"], "-p", os.environ["DA2_TEST_PORT"], "-U", "da2_admin"]
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / "lab.dump"
            subprocess.run(
                [tools / "pg_dump", *base, "-Fc", "-Z1", "-f", dump, os.environ["DA2_TEST_DB"]], check=True
            )
            subprocess.run([tools / "createdb", *base, target], check=True)
            subprocess.run([tools / "pg_restore", *base, "--exit-on-error", "-d", target, dump], check=True)
    os.environ["DA2_TEST_DB"] = target
    with laboratory() as restored:
        actual = checks(restored)
    if expected != actual:
        raise RuntimeError(
            "restored relation or access mismatch",
            sorted(k for k, v in expected.items() if actual.get(k) != v),
        )
    print("Verified restored tables, owners, grants and ordered contents:", len(actual))


if __name__ == "__main__":
    main()
