"""A single, reviewable memory per verified breakthrough, independent of rewards."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.crown import FIELDS
from . import evidence, goal_rewards
from .reward_weeks import SHANGHAI, WEEK, interval_week
from .shared_experience_evidence import long_days, verify
from .shared_experience_query import latest, long_challenges, new_plays, publications, related, unresolved

__all__ = ['Experience', 'headline', 'long_challenges', 'long_days', 'new_play_summary', 'newest_first', 'played_at',
           'recent', 'for_receipt']


def new_play_summary(conn, grant, after_id, now):
    """Return one verified play ID per new endpoint. Goal aliases and evidence repairs add no plays."""
    observed = {}
    multiple = False
    for row in new_plays(conn, grant.player_id, after_id):
        fact = verify(row, conn=conn, grant=grant, now=now)
        if not fact:
            continue
        key = next(_keys(fact))
        if row['prior_detail']:
            try:
                previous = json.loads(row['prior_detail'])['current_observation']
                if (evidence._same_player(previous, fact.current)
                        and previous['record']['stage_cnt'] >= fact.current['record']['stage_cnt']):
                    continue
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        observed.setdefault(key, fact.id)
        multiple |= (fact.current['record']['stage_cnt'] - (fact.previous['record'].get('stage_cnt') or 0)) != 1
    return frozenset(observed.values()), multiple


@dataclass(frozen=True, slots=True)
class Experience:
    """Only substantiated claims leave this boundary. No accounts, raw observations or user copy."""
    key: str
    keys: tuple[str, ...]
    cursor: int
    chart: str
    event_ids: tuple[int, ...]
    kind: str
    priority: int
    observed_at: int
    occurred_at: int | None
    interval_start: int | None
    interval_end: int | None
    reward_week: int | None
    target_id: int | None
    level: str | None
    goal: bool
    gold: bool
    long_days: int | None
    first_play: bool
    pb_before: int | None
    pb_after: int | None
    pb_delta: int | None
    crown: str | None
    labels: frozenset[str]
    recorded_weeks: int
    goal_kind: str | None = None
    goal_week: int | None = None
    progress_target_id: int | None = None
    previous_gap: int | None = None
    gap: int | None = None
    progress_count: int = 0
    support_ids: tuple[int, ...] = ()
    self_chosen: bool = False
    play_id: int | None = None
    play_week: int | None = None
    play_at: int | None = None
    debut_at: int | None = None
    gold_week: int | None = None
    standing_only: bool = False
    pending_history: bool = False

    @property
    def plain_practice(self):
        """Only a lone attendance. A sibling grade, badge or correction gets its own row."""
        return (self.kind == 'practice' and self.play_id is not None and self.event_ids == (self.play_id,)
                and not (self.pending_history or self.first_play or self.crown or self.target_id or self.pb_delta)
                and self.labels <= {'熟悉的旋律', '久别重逢'})


def score_keys(chart, current):
    """Stable aliases for a play and a best, including when the receipt is refined."""
    location = [current['source'], current.get('rawChart'), chart]
    record = current['record']
    yield 'practice/' + digest([*location, record['stage_cnt']])
    yield 'pb/' + digest([*location, record['high_score']])


def _keys(fact):
    # A repaired history may locate a previously verified endpoint in another
    # publication. Keep both provenance and milestone aliases for ACK checks.
    location = [fact.current['source'], fact.current.get('rawChart'), fact.chart]
    record = fact.current['record']
    scores = score_keys(fact.chart, fact.current)
    yield next(scores)
    if fact.kind == 'goal':
        yield 'goal/' + str(fact.target_id)
    if fact.gold:
        yield 'gold/' + str(fact.target_id)
    if fact.standing_only:
        return
    module = (fact.spec.get('predicate') or {}).get('module')
    if fact.kind == 'growth-pb' or (fact.kind == 'goal' and module == 'pb'):
        yield next(scores)
    if fact.kind == 'growth-flag' or (fact.kind == 'goal' and module == 'flag'):
        yield 'flag/' + digest([*location, record['best_score_rank']])
    if fact.crown:
        yield 'crown/' + digest([*location, fact.crown])


def _repair_probes(facts):
    kinds = {f.kind for f in facts}
    for fact in facts:
        if fact.kind == 'goal':
            if 'play' not in kinds:
                yield fact.chart, 'play'
            if fact.standing_only:
                for other in ('growth-pb', 'growth-crown', 'growth-flag'):
                    if other not in kinds:
                        yield fact.chart, other
            elif fact.occurred_at is None:
                module = (fact.spec.get('predicate') or {}).get('module')
                if module in ('pb', 'flag', 'crown') and 'growth-' + module not in kinds:
                    yield fact.chart, 'growth-' + module
        # A new best *below* a goal can precede an edit to that score.
        # Both orders must join on physical stage, even on a one-item page.
        if fact.kind == 'play' or fact.kind.startswith('growth-'):
            action = fact.spec.get('origin_action') or fact.spec.get('action') or {}
            if ('goal' not in kinds and isinstance(action, dict)
                    and action.get('module') in ('pb', 'flag', 'crown')):
                yield fact.chart, 'goal'
            if 'play' not in kinds:
                yield fact.chart, 'play'


def _link_repairs(conn, grant, now, batches, *, archive=False):
    probes = {pair for facts in batches.values() for pair in _repair_probes(facts)}
    if not probes:
        return
    anchors = {(f.chart, f.current['publication']) for facts in batches.values() for f in facts}
    known = {key for facts in batches.values() for f in facts for key in _keys(f)}
    for cursor, fact in related(conn, grant, now, probes, archive=archive):
        if (fact.chart, fact.current['publication']) not in anchors and not known.isdisjoint(_keys(fact)):
            batches[cursor] = (*batches.get(cursor, ()), fact)


def _located_goals(batches):
    """A repaired FC at A and a different PB at B are two distinct moments."""
    milestones = defaultdict(list)
    unresolved = []
    for cursor, facts in batches.items():
        for fact in facts:
            if fact.kind == 'goal' and fact.occurred_at is None:
                unresolved.append(fact)
            elif fact.kind in ('growth-crown', 'growth-flag') and fact.occurred_at:
                milestones[fact.chart, fact.kind].append((cursor, fact))
    for goal in unresolved:
        module = (goal.spec.get('predicate') or {}).get('module')
        if module not in ('crown', 'flag'):
            continue
        for cursor, fact in milestones[goal.chart, 'growth-' + module]:
            if (fact.occurred_at <= goal.started_at or fact.previous['sequence'] < goal.baseline['sequence']
                    or fact.current['sequence'] >= goal.current['sequence']
                    or fact.crown != goal.crown
                    or (module == 'flag' and fact.current['record']['best_score_rank'] !=
                        goal.current['record']['best_score_rank'])
                    or fact.current['record']['high_score'] > goal.current['record']['high_score']
                    or evidence._met(goal.spec, fact.previous) is not False
                    or evidence._met(goal.spec, fact.current) is not True):
                continue
            # Attach the undated goal to A only if A also proves its grade.
            # A gold proved only by B must never borrow the earlier FC date.
            same_grade = goal.gold == goal_rewards.gold(goal.spec, fact.previous, fact.current)
            if same_grade and fact.current['record']['high_score'] == goal.current['record']['high_score']:
                continue
            yield goal.id, cursor if same_grade else None
            break


def _groups(batches):
    """Join overlapping evidence, retaining one key for each original fact."""
    by_key, groups = {}, {}
    moved = dict(_located_goals(batches))
    if moved:
        relocated = {cursor: [] for cursor in batches}
        for cursor, facts in batches.items():
            for fact in facts:
                destination = moved.get(fact.id, cursor)
                if destination is None:
                    fact = replace(fact, crown=None)
                    destination = cursor
                relocated[destination].append(fact)
        batches = {cursor: tuple(facts) for cursor, facts in relocated.items() if facts}
    for cursor, facts in batches.items():
        keys = {key for fact in facts for key in _keys(fact)
                if fact.id not in moved or key.startswith(('goal/', 'gold/'))}
        same = {by_key[key] for key in keys if key in by_key}
        identity = max(same | {cursor})
        for other in same:
            known, previous = groups.pop(other)
            keys.update(known)
            facts += previous
        for key in keys:
            by_key[key] = identity
        groups[identity] = keys, facts
    for cursor in sorted(groups, reverse=True):
        yield cursor, *groups[cursor]


def _anniversary(stamp, now):
    if stamp is None:
        return False
    date, today = (datetime.fromtimestamp(t, SHANGHAI).date() for t in (stamp, now))
    return date.year < today.year and (date.month, date.day) == (today.month, today.day)


def _highlight(goal, milestone, pb, first, play):
    if goal and goal.days:
        return 'long_goal', 90, goal
    if milestone and milestone.crown in ('full_combo', 'dondaful_combo'):
        return 'crown', 100, milestone
    if goal and goal.gold:
        return 'gold', 80, goal
    if pb:
        return 'pb', 80, pb
    if goal:
        return 'goal', 70, goal
    if milestone:
        return 'crown', 70, milestone
    if first:
        return 'first_play', 50, first
    return 'practice', 50, play


def _same_play(main, other):
    if main.current['publication'] == other.current['publication']:
        return True
    # A later receipt without a play can be the original endpoint of a
    # repaired chain. Only an identical physical stage and native clock
    # may join its more precise PB to a goal from that receipt.
    return (main.current.get('source') == 'wahlap' and evidence._same_player(main.current, other.current)
            and main.current['record']['stage_cnt'] == other.current['record']['stage_cnt']
            and main.current.get('lastPlayAt') is not None
            and main.current['lastPlayAt'] == other.current['lastPlayAt'])


def _combined_clock(main, *companions):
    """An exact crown must not lend its day to a PB or gold with wider bounds."""
    parts = [main, *(item for item in companions if item is not None and item is not main
                     and _same_play(main, item))]
    if all(item.occurred_at == main.occurred_at and (
            main.occurred_at is not None or (item.interval_start, item.interval_end) ==
            (main.interval_start, main.interval_end)) for item in parts):
        return main.occurred_at, main.interval_start, main.interval_end, main.reward_week
    starts = [item.occurred_at or item.interval_start for item in parts]
    ends = [item.occurred_at or item.interval_end for item in parts]
    lower = None if None in starts else min(starts)
    upper = None if None in ends else max(ends)
    week = interval_week(lower, upper) if all(item.reward_week is not None for item in parts) else None
    return None, lower, upper, week


def _experience(cursor, keys, facts, now):
    goals = [f for f in facts if f.kind in ('goal', 'gold')]
    goal = max(goals, default=None, key=lambda f: (bool(f.days), f.gold,
               goal_levels.LEVELS.index(goal_rewards.level(f.spec)), -f.id))
    milestone = max((f for f in facts if f.crown), default=None,
                key=lambda f: (tuple(FIELDS).index(f.crown), f.kind == 'growth-crown'))
    pb = max((f for f in facts if f.kind == 'growth-pb'), default=None,
             key=lambda f: (f.current['record']['high_score'], f.previous['sequence']))
    play = next((f for f in facts if f.kind == 'play'), None)
    first = next((f for f in facts if f.current['record']['stage_cnt'] == 1
                  and (evidence.known_unplayed(f.previous) or f.kind == 'play'
                       and f.spec['category'] == 'discovery')), None)
    # An edited score may certify an undated standing against a delivered
    # target. Give the actual play its own highlight, PB and clock.
    standing_only = bool(goal and goal.standing_only)
    primary = None if standing_only and (milestone or pb or play) else goal
    kind, priority, main = _highlight(primary, milestone, pb, first, play)
    if not main:
        return None
    if pb and not _same_play(main, pb):
        pb = next((f for f in facts if f.kind == 'growth-pb'
                   and _same_play(main, f)), None)
    labels = set()
    debut_at = None
    debut = first and next((f for f in facts if f.kind == 'growth-flag'
                            and f.current['publication'] == first.current['publication']), None)
    badge = evidence.goal_measurement(debut.spec, debut.current, 'best_score_rank') if debut else None
    if badge is not None and badge >= goal_levels.CROWN_BADGES['clear']:
        labels.add('一鸣惊人')
        if play and play.occurred_at is not None:
            clock = evidence.source_time(first.current.get('bestAt'))
            if not clock or int(clock.timestamp()) == play.occurred_at:
                debut_at = play.occurred_at
        priority = 100
    if goal and goal.days:
        labels.add('终于等到这一天')
    if milestone and milestone.crown == 'full_combo' and evidence.known_unplayed(milestone.baseline):
        labels.add('从初见到全连')
    when, lower, upper, week = _combined_clock(main, primary, milestone, pb, first, debut)
    if _anniversary(when, now):
        labels.add('历史上的今天')
    before = after = delta = None
    if pb:
        before, after = (v['record']['high_score'] for v in (pb.previous, pb.current))
        delta = after - before
        labels.add('再次超越')
    if goal:
        key = f'{goal.kind}/{goal.target_id}'
        goal_kind = (goal.spec.get('predicate') or {}).get('kind') or goal.spec['kind']
    else:
        key = next(_keys(main))
        goal_kind = None
    return Experience(
        key=key, keys=(key, *sorted(keys - {key})), cursor=cursor, chart=main.chart,
        event_ids=tuple(sorted(f.id for f in facts)), kind=kind, priority=priority,
        observed_at=min(f.observed_at for f in facts), occurred_at=when,
        interval_start=lower, interval_end=upper, reward_week=week,
        target_id=goal.target_id if goal else None, level=goal_rewards.level(goal.spec) if goal else None,
        goal=bool(goal and goal.kind == 'goal'), gold=bool(goal and goal.gold),
        goal_kind=goal_kind, standing_only=standing_only,
        goal_week=(goal.ordinary_week if goal.kind == 'goal' else goal.reward_week) if goal else None,
        gold_week=goal.reward_week if goal and goal.gold else None,
        long_days=goal.days if goal else None, first_play=first is not None,
        pb_before=before, pb_after=after, pb_delta=delta, crown=milestone.crown if milestone else None,
        self_chosen=bool(play and not goal and play.spec.get('origin') == 'self'), play_id=play.id if play else None,
        play_week=play.reward_week if play else None, play_at=play.occurred_at if play else None,
        labels=frozenset(labels), debut_at=debut_at, recorded_weeks=int(play is not None and play.reward_week is not None))


def played_at(item):
    """When this happened, as far as it is known. Never use it to claim a date."""
    return item.occurred_at or item.interval_end or item.observed_at


def newest_first(items):
    """The order a player reads, with a play that was proven twice shown once.

    recent() itself stays in cursor order, so a late record cannot make a seek skip or repeat.
    """
    unique = {}
    for item in items:
        unique.setdefault(item.key, item)
    return tuple(sorted(unique.values(), key=lambda item: (played_at(item), item.cursor), reverse=True))


def headline(items):
    """What the latest settlement brought in, without old plays it only caught up on."""
    if not items:
        return ()
    arrived = max(item.observed_at for item in items)
    batch = [item for item in items if item.observed_at == arrived]
    last = max((item.occurred_at or item.interval_end or 0 for item in batch), default=0)
    return tuple(item for item in batch if last - played_at(item) < WEEK)


def for_receipt(conn, grant, now, chart, publication, number):
    """Look up one original fact even when its repaired group now sorts on a later page."""
    from .shared_experience_history import enrich_page
    groups = publications(conn, grant, now, {(chart, publication): number}, archive=True)
    if not groups or not any(f.id == number for f in groups[number]):
        return None
    grant.verify(grant.player_id)
    facts = groups[number]
    batches = {max(f.id for f in facts): facts}
    _link_repairs(conn, grant, now, batches, archive=True)
    for cursor, keys, linked in _groups(batches):
        if any(f.id == number for f in linked):
            if item := _experience(cursor, keys, linked, now):
                return enrich_page(conn, grant, now, [(item, linked)], archive=True)[0]
    return None


def recent(conn, grant, now, *, limit=12, before=None, enrich=False, unseen=False, known=None, archive=False,
           check_gaps=False):
    """Newest observation first. Seek with the last .cursor, never use query time as play time."""
    if type(limit) is not int or not 1 <= limit <= 48 or (before is not None and type(before) is not int):
        raise ValueError('Invalid shared experience page')
    groups = latest(conn, grant, now, limit + int(before is not None), before, unseen=unseen, archive=archive)
    if groups:
        grant.verify(grant.player_id)
        _link_repairs(conn, grant, now, groups, archive=archive)
    entries = []
    for cursor, keys, facts in _groups(groups):
        if before is not None and cursor >= before:
            continue
        item = _experience(cursor, keys, facts, now)
        if item:
            entries.append((item, facts))
            if len(entries) == limit:
                break
    if enrich and entries:
        from .shared_experience_history import enrich_page
        return enrich_page(conn, grant, now, entries, known, archive=archive)
    if check_gaps and entries and not archive:
        pending = unresolved(conn, grant.player_id, (f for _, facts in entries for f in facts))
        if pending:
            return tuple(replace(item, pending_history=not pending.isdisjoint(item.event_ids))
                         for item, _ in entries)
    return tuple(item for item, _ in entries)
