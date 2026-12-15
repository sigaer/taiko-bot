"""One-shot recovery of the previously unrepresented game. No runtime legacy reader."""
from hashlib import sha256
import json
from pathlib import Path

from psycopg2.extras import Json
import os
import pwd
import psycopg2
from random_increment import RUN

BASE = Path('/home/sigaer/taiko/data/draw_guess')


def database():
    uid = os.geteuid()
    try:
        os.seteuid(pwd.getpwnam('taiko-pg').pw_uid)
        return psycopg2.connect(host='/run/taiko-da2-pg', port=55432, dbname='taiko_da2',
                                user='taiko_db_admin', application_name='draw-guess-import')
    finally:
        os.seteuid(uid)


def main():
    source = BASE / 'records.json'
    raw = source.read_bytes()
    data = json.loads(raw)
    records, players = data['records'], data['user_guess_stats']
    if not records or not players or data['next_id'] <= max(row['id'] for row in records):
        raise ValueError('Invalid game snapshot')
    with database() as db, db.cursor() as cur:
        cur.execute("""SELECT system_identifier::text,current_database(),current_setting('cluster_name')
                       FROM pg_control_system()""")
        if cur.fetchone() != ('7719078179474263129', 'taiko_da2', 'taiko-da2'):
            raise RuntimeError('Unexpected database')
        cur.execute("SELECT run_id::text FROM control.migration_run WHERE source_system='runtime'")
        if cur.fetchall() != [(RUN,)]:
            raise RuntimeError('Unexpected run')
        cur.execute(Path(__file__).with_name('viewer_admin.sql').read_text())
        cur.execute('INSERT INTO control.draw_guess_game(run_id,next_id,players) VALUES(%s,%s,%s)',
                    (RUN, data['next_id'], Json(players)))
        expected = {}
        for row in records:
            rid = int(row['id'])
            path = BASE / 'images' / f'{rid}.png'
            if path != BASE / row['image_file'] or path.resolve(strict=True) != path:
                raise ValueError('Invalid image path')
            image = path.read_bytes()
            if not image.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('Invalid PNG')
            expected[rid] = (row, sha256(image).digest())
            cur.execute('INSERT INTO control.draw_guess_record VALUES(%s,%s,%s,%s)',
                        (RUN, rid, Json(row), image))
        cur.execute('SELECT id,record,sha256(image) FROM control.draw_guess_record WHERE run_id=%s', (RUN,))
        if {rid: (row,bytes(digest)) for rid,row,digest in cur} != expected:
            raise RuntimeError('Record or image mismatch')
        cur.execute('SELECT next_id,players FROM control.draw_guess_game WHERE run_id=%s', (RUN,))
        if cur.fetchone() != (data['next_id'], players) or source.read_bytes() != raw:
            raise RuntimeError('Player or snapshot mismatch')
    print('Committed', len(records), 'records and images,', len(players), 'players')


if __name__ == '__main__':
    main()
