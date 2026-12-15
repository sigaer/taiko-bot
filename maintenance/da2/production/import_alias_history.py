"""Restore only the otherwise missing historical alias audit log."""
import json
from pathlib import Path

from psycopg2.extras import Json
from import_draw_guess import database, RUN


def main():
    rows = json.loads(Path('/home/sigaer/taiko/logs/alias_action_log.json').read_bytes())
    if not rows or not all(r['time'] and r['action'] for r in rows):
        raise ValueError('Invalid history')
    with database() as db, db.cursor() as cur:
        cur.execute("""SELECT system_identifier::text,current_database(),current_setting('cluster_name')
                       FROM pg_control_system()""")
        if cur.fetchone() != ('7719078179474263129', 'taiko_da2', 'taiko-da2'):
            raise RuntimeError('Unexpected database')
        cur.execute(Path(__file__).with_name('viewer_titles.sql').read_text())
        cur.executemany('INSERT INTO admin.alias_history VALUES(%s,%s,%s)',
                        [(RUN,i,Json(row)) for i,row in enumerate(rows)])
        cur.execute('SELECT entry FROM admin.alias_history WHERE run_id=%s ORDER BY ordinal',(RUN,))
        if [row[0] for row in cur] != rows:
            raise RuntimeError('Alias audit mismatch')
    print('History verified', len(rows))


if __name__ == '__main__':
    main()
