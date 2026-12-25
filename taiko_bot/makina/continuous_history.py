"""Verified continuous facts consumed by the existing achievements and album."""
import json

from taiko_bot.portfolio.store_queries import ready
from taiko_bot.portfolio.acceptance import digest


def news(conn, player, observed_at):
    """(earliest, latest) clock of every fact first seen in one settlement.

    A sync writes the last known play of a chart again for each open goal. Those repeats are old news and
    must not look like late evidence.
    """
    rows = conn.execute('SELECT id,chart,kind,target_id,occurred_at,interval_start,interval_end FROM practice_event '
                        'WHERE player=? AND observed_at=?', (player, observed_at)).fetchall()
    known, charts = set(), sorted({row['chart'] for row in rows if row['occurred_at'] is not None})
    for at in range(0, len(charts), 400):
        part = charts[at:at + 400]
        known.update(map(tuple, conn.execute(
            'SELECT DISTINCT chart,kind,target_id,occurred_at FROM practice_event WHERE player=? AND chart IN ('
            + ','.join('?' * len(part)) + ') AND observed_at<? AND occurred_at IS NOT NULL',
            (player, *part, observed_at)).fetchall()))
    for row in rows:
        at = row['occurred_at']
        if at is None:
            yield row['interval_start'], row['interval_end']
        elif (row['chart'], row['kind'], row['target_id'], at) not in known:
            yield at, at


def records(conn, player):
    if not ready(conn, 'practice_event'):
        return
    plays, specs, references = {}, {}, {}
    # Gold is a grade of a goal already recorded, not another practice. A settlement replays every
    # fact, and only a new crown has something to read from the large evidence document.
    for row in conn.execute("SELECT id,kind,chart,publication,spec,grade,occurred_at,interval_start,interval_end,reward_week,"
                            "CASE WHEN detail LIKE ? THEN detail END AS detail "
                            "FROM practice_event WHERE player=? AND kind<>'gold' ORDER BY id", ('%"crowns"%', player)):
        # Goals keep one wording for months: read each once per replay.
        spec = specs.get(row['spec'])
        if spec is None:
            spec = specs[row['spec']] = json.loads(row['spec'])
        behavior = spec.get('behavior_category', spec['category'])
        group = row['chart'], row['publication']
        if row['kind'] == 'play':
            plays[group] = behavior
        elif behavior in ('replay', 'discovery') and plays.get(group) == behavior:
            continue  # one fact, not an extra completion for a duplicate goal
        if group not in references:
            references[group] = 'continuous/'+digest(group)
        crowns = json.loads(row['detail']).get('crowns', ()) if row['detail'] else ()
        commission_key = None
        if row['kind'] == 'goal' and behavior in ('score_growth', 'specialist', 'crown'):
            action = spec.get('action') or {}
            commission_key = digest([row['chart'], behavior, (spec.get('predicate') or {}).get('lifecycle'),
                                     action.get('kind'), action.get('trainingStage')])
        yield dict(id='continuous/'+str(row['id']), event_id=row['id'], week=row['reward_week'],
                   spec=row['spec'], behavior=behavior, chart=row['chart'], grade=row['grade'], occurred_at=row['occurred_at'],
                   interval_start=row['interval_start'], interval_end=row['interval_end'],
                   baseline=None, observation=None, continuous=True,
                   reference=references[group], commission_key=commission_key,
                   crown_stages=crowns,
                   crowns=['fc' if stage == 2 else 'df' for stage in crowns if stage in (2, 3)])
