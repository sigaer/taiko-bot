"""Shared game rows. A concurrent Viewer edit must not be overwritten by a Bot snapshot."""
from copy import deepcopy

from psycopg2.extras import Json

from .ops.production import acceptance, settings


def load():
    run = settings()[1]
    with acceptance('control') as cur:
        cur.execute('SELECT revision,next_id,players FROM control.draw_guess_game WHERE run_id=%s', (run,))
        game = cur.fetchone()
        if game is None:
            raise ValueError('Missing draw-guess game')
        cur.execute('SELECT record FROM control.draw_guess_record WHERE run_id=%s ORDER BY id', (run,))
        records = [row[0] for row in cur]
        if not records:
            raise ValueError('Missing draw-guess questions')
    return dict(revision=game[0], next_id=game[1], user_guess_stats=game[2], records=records,
                original={row['id']: deepcopy(row) for row in records})


def image(record_id):
    with acceptance('control') as cur:
        cur.execute('SELECT image FROM control.draw_guess_record WHERE run_id=%s AND id=%s',
                    (settings()[1], record_id))
        row = cur.fetchone()
        if not row:
            raise ValueError('Missing draw-guess image')
        return bytes(row[0])


def save(data, png=None):
    run = settings()[1]
    with acceptance('control', readonly=False) as cur:
        cur.execute("""UPDATE control.draw_guess_game SET revision=revision+1,next_id=%s,players=%s
                       WHERE run_id=%s AND revision=%s""",
                    (data['next_id'], Json(data['user_guess_stats']), run, data['revision']))
        if cur.rowcount != 1:
            raise RuntimeError('题库已有更新，请重试')
        for row in data['records']:
            key = row['id']
            previous = data['original'].get(key)
            if previous == row:
                continue
            if previous is None:
                if not png or key != data['next_id'] - 1:
                    raise ValueError('Missing new drawing')
                cur.execute('INSERT INTO control.draw_guess_record(run_id,id,record,image) VALUES(%s,%s,%s,%s)',
                            (run, key, Json(row), png))
            else:
                cur.execute('UPDATE control.draw_guess_record SET record=%s WHERE run_id=%s AND id=%s',
                            (Json(row), run, key))
            if cur.rowcount != 1:
                raise RuntimeError('Missing draw-guess record')
