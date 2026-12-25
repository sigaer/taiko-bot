"""Verified continuous facts consumed by the existing achievements and album."""
import json

from taiko_bot.portfolio.store_queries import ready
from taiko_bot.portfolio.acceptance import digest


def records(conn, player):
    if not ready(conn, 'practice_event'):
        return
    plays = {}
    # Gold is a grade of a goal already recorded, not another practice. A settlement replays every
    # fact, and only a new crown has something to read from the large evidence document.
    for row in conn.execute("SELECT id,kind,chart,publication,spec,grade,occurred_at,interval_start,interval_end,reward_week,"
                            "CASE WHEN detail LIKE ? THEN detail END AS detail "
                            "FROM practice_event WHERE player=? AND kind<>'gold' ORDER BY id", ('%"crowns"%', player)):
        spec = json.loads(row['spec'])
        behavior = spec.get('behavior_category', spec['category'])
        group = row['chart'], row['publication']
        if row['kind'] == 'play':
            plays[group] = behavior
        elif behavior in ('replay', 'discovery') and plays.get(group) == behavior:
            continue  # one fact, not an extra completion for a duplicate goal
        crowns = json.loads(row['detail']).get('crowns', ()) if row['detail'] else ()
        commission_key = None
        if row['kind'] == 'goal' and behavior in ('score_growth', 'specialist', 'crown'):
            action = spec.get('action') or {}
            commission_key = digest([row['chart'], behavior, (spec.get('predicate') or {}).get('lifecycle'),
                                     action.get('kind'), action.get('trainingStage')])
        yield dict(id='continuous/'+str(row['id']), event_id=row['id'], week=row['reward_week'],
                   spec=row['spec'], grade=row['grade'], occurred_at=row['occurred_at'],
                   interval_start=row['interval_start'], interval_end=row['interval_end'],
                   baseline=None, observation=None, continuous=True,
                   reference='continuous/'+digest(group), commission_key=commission_key,
                   crown_stages=crowns,
                   crowns=['fc' if stage == 2 else 'df' for stage in crowns if stage in (2, 3)])
