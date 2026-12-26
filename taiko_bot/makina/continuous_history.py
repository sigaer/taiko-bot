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


def records(conn, player, *, after=None, through=None, crowns_only=False, weeks=None, earlier_than=None,
            with_references=True):
    """The full audit needs stable reference strings. Albums and the incremental
    projection already use the pair (chart, publication), so no digest is needed there.
    """
    if not ready(conn, 'practice_event'):
        return
    plays, specs, references = {}, {}, {}
    # A gold is the grade of a previously recorded pass. Only a crown
    # transition needs its evidence body for a permanent counter.
    from . import goal_rewards
    from .practice_revision import for_player
    query = """SELECT id,kind,chart,publication,spec,grade,occurred_at,interval_start,interval_end,reward_week,
        CASE WHEN kind IN ('growth-crown','goal') AND detail LIKE ? THEN detail END AS detail
        FROM practice_event e WHERE player=? AND kind<>'gold' AND """ + for_player()
    args = ['%"crowns"%', player, player]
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
    if earlier_than is not None:
        query += ' AND (COALESCE(occurred_at,interval_start) IS NULL OR COALESCE(occurred_at,interval_start)<?)'
        args.append(earlier_than)
    if after is not None:
        query += ' AND id>?'
        args.append(after)
    if through is not None:
        query += ' AND id<=?'
        args.append(through)
    for number, kind, chart, publication, raw, grade, at, lower, upper, week, detail in conn.execute(
            query + ' ORDER BY id', args):
        # Goals keep one wording for months: read each once per replay.
        spec = specs.get(raw)
        if spec is None:
            spec = specs[raw] = json.loads(raw)
        behavior = spec.get('behavior_category', spec['category'])
        group = chart, publication
        if kind == 'goal' and goal_rewards.basic_exploration(spec):
            # A deferred receipt may even precede the play row in id order.
            # A real first play is not also a return to this chart.
            continue
        if kind == 'play':
            plays[group] = behavior
        elif behavior in ('replay', 'discovery') and plays.get(group) == behavior:
            continue  # one fact, not an extra completion for a duplicate goal
        if with_references and group not in references:
            references[group] = 'continuous/'+digest(group)
        crowns = json.loads(detail).get('crowns', ()) if detail else ()
        commission_key = None
        if kind == 'goal' and behavior in ('score_growth', 'specialist', 'crown'):
            action = spec.get('action') or {}
            commission_key = digest([chart, behavior, (spec.get('predicate') or {}).get('lifecycle'),
                                     action.get('kind'), action.get('trainingStage')])
        yield dict(id='continuous/'+str(number), event_id=number, week=week,
                   publication=publication, kind=kind,
                   spec=raw, behavior=behavior, chart=chart, grade=grade, occurred_at=at,
                   interval_start=lower, interval_end=upper,
                   baseline=None, observation=None, continuous=True, parsed_spec=spec,
                   reference=references.get(group), commission_key=commission_key,
                   crown_stages=crowns,
                   crowns=['fc' if stage == 2 else 'df' for stage in crowns if stage in (2, 3)])
