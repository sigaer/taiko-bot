"""Install both worktrees' schema versions in dependency order in the dedicated lab."""

from da2_identity import setup
from .db import SQL, install, laboratory


def prepare(conn):
    for domain in ("archive", "score", "principal", "portfolio", "growth", "catalog", "compute", "control"):
        install(conn, domain, SQL / (domain + ".sql"))
    for domain in ("identity", "product", "annual", "community", "ugc", "admin"):
        setup(conn, domain)
    install(conn, "contracts", SQL / "contracts.sql")


if __name__ == "__main__":
    with laboratory() as c:
        prepare(c)
