"""Optional cross-observation context for the history page, outside the home path."""
from calendar import monthrange
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from itertools import chain
import json

from . import continuous_targets, evidence
from .reward_weeks import SHANGHAI
from .shared_experience_evidence import delivered
from .shared_experience_query import context, score_targets, unresolved


def _six_months_apart(earlier, later):
    # Even the latest possible earlier play must be six calendar months before
    # the earliest possible later one. This never implies an absence in between.
    start = earlier.occurred_at or earlier.interval_end
    end = later.occurred_at or later.interval_start
    if not start or not end:
        return False
    old = datetime.fromtimestamp(start, SHANGHAI)
    year, month = old.year + int(old.month > 6), (old.month + 5) % 12 + 1
    day = min(old.day, monthrange(year, month)[1])
    return old.replace(year=year, month=month, day=day).timestamp() <= end


def _score_key(fact):
    action = fact.spec.get('origin_action')
    if fact.kind != 'growth-pb' or not isinstance(action, dict) or action.get('module') != 'pb':
        return None
    return continuous_targets.key(dict(fact.spec, predicate=action, kind='pb', category='score_growth'))


def _targets(conn, player, now, entries):
    keys = {key for _, facts in entries for f in facts if (key := _score_key(f))}
    targets = {}
    for row in score_targets(conn, player, keys):
        try:
            spec, base = json.loads(row['spec']), json.loads(row['baseline'])
            line = spec['predicate']['lifecycle']['threshold']
            if type(line) is int and delivered(row, spec, base, now):
                targets[row['goal_key']] = row['id'], row['started_at'], line, base
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return targets


def _progress(item, facts, history, targets):
    pb = next((f for f in facts if _score_key(f) in targets
               and f.current['record']['high_score'] == item.pb_after
               and f.previous['record']['high_score'] == item.pb_before), None)
    if not pb:
        return {}, ()
    key = _score_key(pb)
    target, start, line, base = targets[key]
    observations = []
    for fact in sorted(history, key=lambda f: f.current['sequence']):
        if (_score_key(fact) != key or not evidence._same_player(base, fact.current)
                or fact.current['sequence'] > pb.current['sequence'] or fact.previous['sequence'] < base['sequence']
                or (fact.occurred_at or fact.interval_start or 0) <= start):
            continue
        before = fact.previous['record']['high_score']
        if not base['record']['high_score'] <= before < line:
            continue
        # Two overlapping proofs of one change are not two independent steps.
        if observations and (fact.previous['sequence'] < observations[-1].current['sequence']
                             or before < observations[-1].current['record']['high_score']):
            continue
        observations.append(fact)
    if not observations or observations[-1].id != pb.id:
        return {}, ()
    return dict(progress_target_id=target, previous_gap=line - pb.previous['record']['high_score'],
                gap=max(0, line - pb.current['record']['high_score']), progress_count=len(observations)), observations


def enrich_page(conn, grant, now, entries, known=None, *, archive=False):
    """known, when given, receives the evidence verified here for each chart's newest item, by cursor."""
    charts = {}
    for item, _ in entries:
        charts.setdefault(item.chart, item.cursor)
    history = defaultdict(list)
    verified = {f.id: f for _, facts in entries for f in facts if f.kind in ('play', 'growth-pb')}
    for fact in context(conn, grant, now, charts, archive=archive, verified=verified):
        history[fact.chart].append(fact)
    # A temporary hole in the Publication chain may hide a reset. Keep
    # the row accessible in the live timeline, but do not let it date
    # itself or supply weeks to its neighbours. The permanent album has
    # its own amendment path and keeps its original receipt identities.
    pending = frozenset()
    if not archive:
        pending = unresolved(conn, grant.player_id, chain((f for _, facts in entries for f in facts),
                                                          chain.from_iterable(history.values())))
        if pending:
            for group in history.values():
                group[:] = [f for f in group if f.id not in pending]
    if known is not None:
        known.update((cursor, tuple(history[chart])) for chart, cursor in charts.items())
    targets = _targets(conn, grant.player_id, now, entries)
    result = []
    for item, facts in entries:
        known = history[item.chart]
        awaiting = not pending.isdisjoint(item.event_ids)
        progress, steps = _progress(item, facts, known, targets)
        labels = set(item.labels)
        if len(steps) >= 2:
            labels.add('一次次靠近')
        play = next((f for f in facts if f.kind == 'play'), None)
        plays = [other for other in known if other.kind == 'play' and play
                 and other.current['sequence'] < play.current['sequence']]
        if play and any(_six_months_apart(old, play) for old in plays):
            labels.add('久别重逢')
        if play and play.id not in pending:
            plays.append(play)
        weeks = {p.reward_week for p in plays if p.reward_week is not None}
        if len(weeks) >= 2:
            labels.add('熟悉的旋律')
        support = {f.id for f in (*steps, *plays)} - set(item.event_ids)
        result.append(replace(item, labels=frozenset(labels), recorded_weeks=len(weeks), pending_history=awaiting,
                              support_ids=tuple(sorted(support)), **progress))
    return tuple(result)
