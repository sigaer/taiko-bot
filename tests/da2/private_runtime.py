"""Per-test PostgreSQL databases. Slim songs and scores are *not* run scoped."""

from contextlib import contextmanager
from uuid import uuid4

from psycopg2 import sql

from da2.db import laboratory


@contextmanager
def scratch_database(*, template="template0"):
    """Only create and remove our own databases in an already confirmed lab."""
    name = f"da2_qa_{uuid4().hex}_test"
    with laboratory() as admin, admin.cursor() as cur:
        admin.autocommit = True
        cur.execute("SELECT 1 FROM pg_database WHERE datname='taiko_da2'")
        if cur.fetchone():
            raise RuntimeError("refusing a cluster that holds taiko_da2")
        cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
            sql.Identifier(name), sql.Identifier(template)))
        try:
            yield name
        finally:
            cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
