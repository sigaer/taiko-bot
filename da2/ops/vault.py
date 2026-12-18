"""Provision fresh service credentials into encrypted files. Never print credentials or put them in argv."""
import os
from pathlib import Path
import secrets
import subprocess

from psycopg2 import extensions, sql

from .access import BUDGET
from .production import CLUSTER, DATABASE, PORT


def enroll(admin, directory):
    """New dedicated target only. A failed batch leaves disarmed files for explicit review."""
    directory = Path(directory)
    if (directory.resolve(strict=True) != directory or directory.stat().st_uid != 0
            or directory.stat().st_mode & 0o077 or any(directory.iterdir())):
        raise ValueError("empty private encrypted credential directory required")
    with admin, admin.cursor() as cur:
        cur.execute("""SELECT current_database(),current_setting('cluster_name'),current_setting('port'),
                    current_setting('listen_addresses'),inet_server_addr(),current_setting('password_encryption')""")
        if cur.fetchone() != (DATABASE, CLUSTER, str(PORT), "", None, "scram-sha-256"):
            raise ValueError("wrong provisioning target")
        cur.execute("SET LOCAL log_statement='none'")
        cur.execute("SET LOCAL log_min_duration_statement=-1")
        cur.execute("SET LOCAL log_min_error_statement='panic'")
        for name, (limit, _) in BUDGET.items():
            user = "taiko_" + name
            cur.execute("""SELECT rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR
                rolreplication OR rolbypassrls OR rolinherit) AND rolpassword IS NULL AND rolconnlimit=%s
                FROM pg_authid WHERE rolname=%s""", (limit, user))
            if cur.fetchone() != (True,):
                raise ValueError("unexpected or already enrolled login")
            secret = secrets.token_urlsafe(48)
            filename = "da2-" + name
            # systemd-creds reads from stdin, writes only ciphertext.
            subprocess.run(["/usr/bin/systemd-creds", "encrypt", "--with-key=host", "--name=" + filename,
                            "-", str(directory / filename)], input=secret.encode(), check=True,
                           capture_output=True, timeout=15)
            verifier = extensions.encrypt_password(secret, user, admin, algorithm="scram-sha-256")
            cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(user)), (verifier,))
            cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(sql.Identifier(user)))
