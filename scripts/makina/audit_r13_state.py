"""Read-only aggregate integrity and asset fingerprints; never exports player rows."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


TABLES = ('player','profile','cycle','mission','reward','evidence_event','crown_milestone',
          'activity','inventory_entitlement','achievement_unlock','purchase','equipped_title',
          'purchase_quote','growth_memory','legacy_profile','legacy_milestone')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    args = parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro', uri=True) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        result = dict(application_id=conn.execute('PRAGMA application_id').fetchone()[0],
                      user_version=conn.execute('PRAGMA user_version').fetchone()[0],
                      integrity=conn.execute('PRAGMA integrity_check').fetchone()[0],
                      foreign_key_errors=len(conn.execute('PRAGMA foreign_key_check').fetchall()),tables={})
        for table in TABLES:
            if table not in tables:
                result['tables'][table] = None
                continue
            fingerprint = sha256()
            count = 0
            for row in conn.execute(f'SELECT * FROM {table} ORDER BY rowid'):
                fingerprint.update(json.dumps(tuple(row), ensure_ascii=False,separators=(',',':')).encode())
                fingerprint.update(b'\n')
                count += 1
            result['tables'][table] = dict(rows=count, sha256=fingerprint.hexdigest())
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
