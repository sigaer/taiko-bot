"""Correct evidence on existing cards without removing a player's memento."""
import json

from . import goal_rewards, practice_revision, shared_experience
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
            if before != old['previous_observation']['record']['high_score']:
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


def _grade(album, chart, target):
    """Remove only the old grade. The pass, any later crown and the bookmark survive."""
    grades = {fact['kind'] for fact in goal_rewards.facts(album.conn, album.player, targets=[target])
              if fact['gold']}
    if 'gold' in grades:
        return  # the next pass through the album records this separate upgrade
    for row in list(album.rows[chart]):
        if row.detail.get('target') != target:
            continue
        kind, detail = row.kind, dict(row.detail)
        for field in ('gold_at', 'gold_start', 'gold_end'):
            detail.pop(field, None)
        if 'goal' not in grades:
            detail['tags'] = [name for name in detail['tags'] if name not in ('gold', 'first_gold')]
            detail['keys'] = [key for key in detail['keys'] if key != f'gold/{target}']
            detail.pop('line', None)
            if kind == 'gold':
                kind = 'goal'
        _change(album, row, detail, kind)


def _refuted(album, chart, target):
    """Keep the player's own milestones, card number and favorite."""
    from .keepsakes import RANK
    album.load([chart])
    for row in list(album.rows[chart]):
        detail = dict(row.detail)
        if detail.get('target') != target:
            continue
        for name in ('goal_kind', 'target', 'aim', 'level', 'start_at', 'start_score', 'gap', 'days',
                     'steps', 'gold_at', 'gold_start', 'gold_end', 'line'):
            detail.pop(name, None)
        removed = {'goal', 'gold', 'first_goal', 'first_gold', 'approach', 'long'}
        tags = detail['tags'] = [tag for tag in detail.get('tags', ()) if tag not in removed]
        detail['keys'] = [k for k in detail.get('keys', ()) if k not in (f'goal/{target}', f'gold/{target}')]
        kind = row.kind
        if kind in removed:
            kind = max((t for t in tags if t in RANK), key=RANK.index, default='play')
        _change(album, row, detail, kind)


def reconcile(album, after, top):
    """An interrupted chain can later separate a real play from a score correction."""
    changed = set()
    sql = """SELECT * FROM practice_event WHERE player=? AND id>? AND id<=?
             AND kind IN ('growth-pb','correction','goal') AND event_key LIKE ? ORDER BY id"""
    for row in album.conn.execute(sql, (album.player, after, top, 'revision/%')).fetchall():
        detail = json.loads(row['detail'])
        if not practice_revision.valid(row, detail):
            continue
        chart = row['chart']
        if row['kind'] == 'goal':
            album.load([chart])
            _grade(album, chart, row['target_id'])
            continue
        if detail.get('corrected') == 'goal' and detail.get('refuted_target'):
            _refuted(album, chart, detail['refuted_target'])
        if detail.get('corrected', 'growth-pb') != 'growth-pb':
            continue
        old = album.conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND id=? "
                                 "AND kind='growth-pb'", (album.player, chart, detail['refines'])).fetchone()
        if old:
            album.load([chart])
            _correct(album, chart, json.loads(old[0]), detail if row['kind'] == 'growth-pb' else None)
            changed.add(chart)
    for chart in changed:
        _song(album, chart, top)
