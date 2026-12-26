"""Correct evidence on existing cards without removing a player's memento."""
import json

from . import evidence, goal_rewards, keepsake_days, memories, practice_revision, shared_experience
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
            before = evidence.score_floor(new['previous_observation'])
            after = new['current_observation']['record']['high_score']
            if detail.get('after') != after:
                continue  # another grade on a later play has already superseded it
            if before != evidence.score_floor(old['previous_observation']):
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


def _song(album, chart, top, *, reset=False):
    row = next((r for r in album.rows[chart] if r.key == 'song/' + chart), None)
    if not row:
        return
    # As in a new song card, only claim steps we can re-verify now.
    facts = tuple(context(album.conn, album.grant, album.now, {chart: top}, archive=True))
    scores = {(f.previous['record']['high_score'], f.current['record']['high_score'])
              for f in facts if f.kind == 'growth-pb'}
    detail = dict(row.detail)
    if scores:
        before, after = min(scores)[0], max(b for _, b in scores)
        detail.update(before=before, after=after, delta=after - before, steps=len(scores))
    else:
        for name in ('steps', 'before', 'after', 'delta', 'line'):
            detail.pop(name, None)
    if reset:
        plays = [f for f in facts if f.kind == 'play']
        weeks = {f.reward_week for f in plays if f.reward_week is not None}
        detail.update(weeks=len(weeks) if len(weeks) >= 2 else None, tags=['song'])
        detail.pop('line', None)
        if len(scores) < 2 and len(weeks) < 2:
            return _replace(album, row, plays)
        last = max(facts, key=lambda f: f.current['sequence'])
        clock = last.occurred_at, last.interval_start, last.interval_end
        return album.update(row, 'song', clock, detail, clock[0] or clock[2] or last.observed_at)
    _change(album, row, detail, 'song' if scores or detail.get('weeks') else 'play')


def _verified(album, row, publication, event):
    return shared_experience.for_receipt(album.conn, album.grant, album.now, row.chart, publication, event)


def _write(album, row, item):
    """Rebuild from a surviving receipt. Never carry over the old text or aliases."""
    from . import keepsakes
    album.rewritten.add(row.key)
    tags = keepsakes._tags(item, keepsakes._waited(album, item))
    reunion = keepsakes._reunion(album, item)
    if reunion:
        tags.append('reunion')
    kind = max((t for t in tags if t in keepsakes.RANK), key=keepsakes.RANK.index, default='play')
    facts = dict(keepsakes._facts(album, item, tags), **(reunion or {}))
    clock = keepsakes._clock(item)
    return album.update(row, kind, clock, facts, keepsakes._sort(clock, item.observed_at))


def _replace(album, row, plays):
    for play in sorted(plays, key=lambda f: f.current['sequence'], reverse=True):
        item = _verified(album, row, play.current['publication'], play.id)
        if not item or any(other.key != row.key and not set(item.keys).isdisjoint(other.detail.get('keys', ()))
                           for other in album.rows[row.chart]):
            continue
        return _write(album, row, item)
    return album.update(row, 'amended', (None, None, None), dict(tags=['amended']), row.recorded_at)


def _detach_crown(album, row, moved):
    from .keepsakes import RANK
    detail = dict(row.detail)
    detail['keys'] = [k for k in detail['keys'] if not (k in moved and k.startswith('crown/'))]
    tags = detail['tags'] = [t for t in detail.get('tags', ()) if t not in ('combo', 'perfect', 'clear', 'origin')]
    detail.pop('crown', None)
    detail.pop('line', None)
    kind = row.kind
    if kind in ('combo', 'perfect', 'clear'):
        kind = max((t for t in tags if t in RANK), key=RANK.index, default='play')
    _change(album, row, detail, kind)


def _separate(album, event, old, current):
    """A broad PB and crown may belong to two different plays after repair."""
    end = old['current_observation']
    if (old.get('evidence') != 'durable_source_endpoints' or not evidence.same_source_chart(end, current)
            or current['record']['stage_cnt'] >= end['record']['stage_cnt']):
        return
    chart = event['chart']
    previous = next(shared_experience.score_keys(chart, end))
    for row in list(album.rows[chart]):
        keys = row.detail.get('keys', ())
        if previous not in keys:
            continue
        item = _verified(album, row, event['publication'], event['id'])
        if not item or previous in item.keys:
            continue
        moved = set(keys).intersection(item.keys)
        if not moved:
            continue
        # A bookmark for the breakthrough follows its proven play. When
        # the card still has a later milestone, sever only the stale aliases
        # so normal collection can tell each part with its own clock.
        if row.key in moved or set(keys) - moved == {previous}:
            _write(album, row, item)
            continue
        if any(k.startswith('pb/') for k in moved):
            _correct(album, chart, old, None)
        if any(k.startswith('crown/') for k in moved):
            _detach_crown(album, next(r for r in album.rows[chart] if r.key == row.key), moved)


def _reset(album, chart, detail, top):
    # An interval-only source can prove a goal before it can prove the
    # independent attendance. Such a card has no matching play row yet.
    original = album.conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND id=? AND kind=?",
                                  (album.player, chart, detail['refines'], detail['corrected'])).fetchone()
    if not original:
        return
    old = json.loads(original[0])
    end = old['current_observation']
    alias = next(shared_experience.score_keys(chart, end))
    album.load([chart])
    affected = [row for row in album.rows[chart] if alias in row.detail.get('keys', ()) or
                old.get('occurred_at') and row.detail.get('previous_at') == old['occurred_at']]
    if not affected:
        return
    plays = [f for f in context(album.conn, album.grant, album.now, {chart: top}, archive=True)
             if f.kind == 'play' and evidence.same_source_chart(f.current, end)]
    # A pass and its later upgrade may be on one card. Prefer the surviving
    # play already on that card, then a restored play inside this exact gap.
    recovered = [f for f in plays if old['previous_observation']['sequence'] < f.current['sequence'] < end['sequence']
                 and f.current['record']['stage_cnt'] > end['record']['stage_cnt']]
    for row in affected:
        known = [f for f in plays if next(shared_experience.score_keys(chart, f.current)) in row.detail.get('keys', ())]
        _replace(album, row, known or recovered)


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
        for name in ('goal_kind', 'target', 'aim', 'level', 'start_at', 'start_score', 'gap', 'days', 'standing_only',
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
    changed, resets = set(), set()
    sql = """SELECT * FROM practice_event WHERE player=? AND id>? AND id<=?
             AND kind IN ('growth-pb','growth-crown','correction','goal') AND event_key LIKE ? ORDER BY id"""
    for row in album.conn.execute(sql, (album.player, after, top, 'revision/%')).fetchall():
        detail = json.loads(row['detail'])
        if not practice_revision.valid(row, detail):
            continue
        chart = row['chart']
        if detail.get('corrected') == 'growth-crown' and detail.get('attribution') == 'counter_correction':
            _reset(album, chart, detail, top)
            continue
        if detail.get('attribution') == 'counter_reset':
            memories.withdraw_milestones(album.conn, album.player, chart, detail)
            if detail['corrected'] in ('play', 'goal', 'gold'):
                _reset(album, chart, detail, top)
            if detail['corrected'] == 'play':
                resets.add(chart)
                continue
        if row['kind'] == 'goal':
            album.load([chart])
            if detail.get('standing_only_by') and json.loads(row['spec'])['category'] == 'crown':
                # A provisional standing may have been the only receipt
                # supplying a crown. A surviving real crown will be
                # collected from the verified experience below.
                for card in list(album.rows[chart]):
                    if card.detail.get('target') == row['target_id'] and card.detail.get('crown'):
                        _detach_crown(album, card, card.detail['keys'])
            _grade(album, chart, row['target_id'])
            continue
        if detail.get('corrected') == 'goal' and detail.get('refuted_target'):
            _refuted(album, chart, detail['refuted_target'])
        if detail.get('corrected') == 'gold' and detail.get('refuted_target'):
            album.load([chart])
            _grade(album, chart, detail['refuted_target'])
        if row['kind'] == 'correction' and detail['corrected'] != 'growth-pb':
            continue
        kind = detail.get('corrected', row['kind'])
        old = album.conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND id=? "
                                 "AND kind=?", (album.player, chart, detail['refines'], kind)).fetchone()
        if old:
            album.load([chart])
            prior = json.loads(old[0])
            if row['kind'] != 'correction':
                _separate(album, row, prior, detail['current_observation'])
            if kind == 'growth-pb':
                _correct(album, chart, prior, detail if row['kind'] == 'growth-pb' else None)
                changed.add(chart)
    for chart in changed | resets:
        _song(album, chart, top, reset=chart in resets)
    if resets:
        album.load([''])
        rows = [row for row in album.rows[''] if row.kind == 'day']
        counts = keepsake_days.totals(album.conn, album.player, (r.occurred_at for r in rows))
        for row in rows:
            _change(album, row, dict(row.detail, **counts[row.occurred_at]), 'day')
