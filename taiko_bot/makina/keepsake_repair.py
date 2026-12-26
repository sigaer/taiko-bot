"""Correct evidence on existing cards without removing a player's memento."""
import json

from . import practice_revision, shared_experience
from .shared_experience_query import context


def _change(album, row, detail, kind):
    clock = row.occurred_at, row.interval_start, row.interval_end
    album.update(row, kind, clock, detail, row.sort_at)


def _correct(album, chart, old, new):
    play, score = shared_experience.score_keys(chart, old['current_observation'])
    for row in list(album.rows[chart]):
        detail = dict(row.detail)
        keys = detail.get('keys', ())
        if play not in keys or score not in keys:
            continue
        kind = row.kind
        if new:
            before, after = (new[k]['record']['high_score'] for k in ('previous_observation', 'current_observation'))
            if detail.get('after') != after:
                continue  # another grade on a later play has already superseded it
            detail.update(before=before, delta=after - before, revised_base=True)
        else:
            detail['keys'] = [k for k in keys if k != score]
            if not any(k.startswith('pb/') for k in detail['keys']):
                detail['tags'] = [t for t in detail.get('tags', ()) if t != 'pb']
                for name in ('before', 'after', 'delta', 'line', 'revised_base'):
                    detail.pop(name, None)
                if kind == 'pb':
                    kind = 'clear' if 'clear' in detail['tags'] else 'play'
        _change(album, row, detail, kind)


def _song(album, chart, top):
    row = next((r for r in album.rows[chart] if r.kind == 'song'), None)
    if not row:
        return
    # As in a new song card, only claim steps we can re-verify now.
    scores = {(f.previous['record']['high_score'], f.current['record']['high_score'])
              for f in context(album.conn, album.grant, album.now, {chart: top}, archive=True) if f.kind == 'growth-pb'}
    detail = dict(row.detail)
    if scores:
        before, after = min(scores)[0], max(b for _, b in scores)
        detail.update(before=before, after=after, delta=after - before, steps=len(scores))
    else:
        for name in ('steps', 'before', 'after', 'delta', 'line'):
            detail.pop(name, None)
    _change(album, row, detail, 'song' if scores or detail.get('weeks') else 'play')


def reconcile(album, after, top):
    """An interrupted chain can later separate a real play from a score correction."""
    changed = set()
    sql = """SELECT * FROM practice_event WHERE player=? AND id>? AND id<=?
             AND kind IN ('growth-pb','correction') AND event_key LIKE ? ORDER BY id"""
    for row in album.conn.execute(sql, (album.player, after, top, 'revision/%')).fetchall():
        detail = json.loads(row['detail'])
        if not practice_revision.valid(row, detail) or detail.get('corrected', 'growth-pb') != 'growth-pb':
            continue
        chart = row['chart']
        old = album.conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND id=? "
                                 "AND kind='growth-pb'", (album.player, chart, detail['refines'])).fetchone()
        if old:
            album.load([chart])
            _correct(album, chart, json.loads(old[0]), detail if row['kind'] == 'growth-pb' else None)
            changed.add(chart)
    for chart in changed:
        _song(album, chart, top)
