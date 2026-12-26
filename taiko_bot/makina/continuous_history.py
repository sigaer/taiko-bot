"""Verified continuous facts consumed by the existing achievements and album."""
import json

from taiko_bot.portfolio.store_queries import ready
from taiko_bot.portfolio.acceptance import digest


def touched_weeks(conn, player, observed_at):
    # DISTINCT would encourage SQLite to walk the entire week index
    # rather than seeking just the handful of new observations.
    return {row[0] for row in conn.execute(
        'SELECT reward_week FROM practice_event WHERE player=? AND observed_at=? AND reward_week IS NOT NULL',
        (player, observed_at))}


def news(conn, player, observed_at, *, before=None):
    """First-seen clocks plus both sides of a correction, including same-clock revisions."""
    # Ordinary evidence after the last closed chapter cannot affect it.
    # A revision can change a score or crown at the same time, or move
    # a milestone to another chapter. Revisit only its two receipts.
    limit = 'COALESCE(e.occurred_at,e.interval_end)<? AND ' if before is not None else ''
    args = (player, observed_at, 'revision/%')
    unseen = """(e.occurred_at IS NULL OR NOT EXISTS(
            SELECT 1 FROM practice_event p WHERE p.player=e.player AND p.chart=e.chart
            AND p.occurred_at IS NOT NULL AND p.occurred_at=e.occurred_at AND p.kind=e.kind AND p.observed_at<e.observed_at
            AND (p.target_id=e.target_id OR (p.target_id IS NULL AND e.target_id IS NULL))))"""
    rows = conn.execute("""SELECT e.occurred_at,e.interval_start,e.interval_end,e.event_key FROM practice_event e
        WHERE e.player=? AND e.observed_at=? AND (e.event_key LIKE ? OR (""" + limit + unseen + '))',
                        (*args, before) if before is not None else args)
    prior = []
    for at, start, end, key in rows:
        if key.startswith('revision/'):
            prior.append(int(key.partition('/')[2]))
        if before is None or (at if at is not None else end or before) < before:
            yield (at, at) if at is not None else (start, end)
    for offset in range(0, len(prior), 150):
        batch = prior[offset:offset + 150]
        sql = ('SELECT occurred_at,interval_start,interval_end FROM practice_event WHERE player=? AND id IN ('
               + ','.join('?' for _ in batch) + ')')
        for at, start, end in conn.execute(sql, (player, *batch)):
            if before is None or (at if at is not None else end or before) < before:
                yield (at, at) if at is not None else (start, end)


def records(conn, player, *, after=None, through=None, crowns_only=False, weeks=None):
    if not ready(conn, 'practice_event'):
        return
    plays, specs, references = {}, {}, {}
    # A gold is the grade of a previously recorded pass. Only a crown
    # transition needs its evidence body for a permanent counter.
    from . import goal_rewards
    from .practice_revision import current
    query = """SELECT id,kind,chart,publication,spec,grade,occurred_at,interval_start,interval_end,reward_week,
        CASE WHEN kind IN ('growth-crown','goal') AND detail LIKE ? THEN detail END AS detail
        FROM practice_event e WHERE player=? AND kind<>'gold' AND """ + current()
    args = ['%"crowns"%', player]
    if crowns_only:
        query += " AND kind IN ('growth-crown','goal')"
    if weeks is not None:
        known = [week for week in weeks if week is not None]
        filters = ['reward_week IS NULL'] if None in weeks else []
        if known:
            filters.append('reward_week IN (' + ','.join('?' for _ in known) + ')')
            args.extend(known)
        if not filters:
            return
        query += ' AND (' + ' OR '.join(filters) + ')'
    if after is not None:
        query += ' AND id>?'
        args.append(after)
    if through is not None:
        query += ' AND id<=?'
        args.append(through)
    for row in conn.execute(query + ' ORDER BY id', args):
        # Goals keep one wording for months: read each once per replay.
        spec = specs.get(row['spec'])
        if spec is None:
            spec = specs[row['spec']] = json.loads(row['spec'])
        behavior = spec.get('behavior_category', spec['category'])
        group = row['chart'], row['publication']
        if row['kind'] == 'goal' and goal_rewards.basic_exploration(spec):
            # A deferred receipt may even precede the play row in id order.
            # A real first play is not also a return to this chart.
            continue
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
                   publication=row['publication'], kind=row['kind'],
                   spec=row['spec'], behavior=behavior, chart=row['chart'], grade=row['grade'], occurred_at=row['occurred_at'],
                   interval_start=row['interval_start'], interval_end=row['interval_end'],
                   baseline=None, observation=None, continuous=True,
                   reference=references[group], commission_key=commission_key,
                   crown_stages=crowns,
                   crowns=['fc' if stage == 2 else 'df' for stage in crowns if stage in (2, 3)])
