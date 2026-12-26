"""Choose among delivered, still authorized continuous goals. Does not issue or mutate recommendations.

select(conn, grant, now, bonus, *, warmup=False, single=False, prior=None, catalog=None) -> Choices
    A tuple of Suggestion, best first. single=True returns at most one and never a goal that is
    out of reach. Choices.reason is '' or, when nothing suits, 'none' (no verifiable goal),
    'new' (nothing was ever delivered), 'basic' (only practice without a line to aim for) or
    'far' (all are distant) or 'rest' (take a break from a stalled goal). They remain on the list.

session(conn, grant, now, bonus, *, catalog=None, exclude=()) -> Session(warmup, carry, challenge)
    One idea per part of the next visit, on different charts, or None where nothing suits:
    warmup is an easy goal on an easy chart, carry one already practised since it was delivered
    (or passed and open for gold), challenge a goal of the hardest level. The warm-up is not a
    harder chart than the challenge while another choice exists. exclude holds chart ids to leave out.

select(warmup=True) is the warm-up of that same session, so the chat, the list and the letter agree.

Both probe only the shortlist, and at most five recent play edges per chart for a possible pause.
"""
from collections import Counter
from dataclasses import dataclass, replace
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.outcomes import source_interval_delta
from . import candidates, evidence, goal_rewards, goal_shortlist, practice_progress
from .adaptive import CONFIG
from .plan_state import settings
from .shared_experience_evidence import authorized, delivered, verify
from .shared_experience_query import RECEIPT_JOIN, _FACTS

NEAR = goal_shortlist.NEAR
DAY = 86_400
REST_AFTER = 14 * DAY
REST_TRIES = goal_shortlist.REST_TRIES
# The largest daily point band is an explicit challenge, never described as an easy warm-up or continuation.
ROUTINE_STEP = 20_000


class Choices(tuple):
    reason = ''


@dataclass(frozen=True, slots=True)
class Session:
    warmup: object = None
    carry: object = None
    challenge: object = None


def _choices(items, reason=''):
    result = Choices(items)
    result.reason = reason
    return result


@dataclass(frozen=True, slots=True)
class Suggestion:
    number: int
    started: int
    chart: str
    level: str
    spec: dict
    passed: bool
    reading: int | None
    score: int | None
    ordinary_gap: int | None
    gold_line: int | None
    gold_gap: int | None
    adds_gold: bool
    adds_level: bool
    lane: str
    reach: int
    bonus: int  # weight of the weekly extras this goal can realistically fill
    aim: int | None  # points to the line that matters now, None where no points are measured
    tries: int
    gained: bool
    rise: int = 0  # verified points gained on this chart since the goal was delivered
    gold_reach: int = goal_shortlist.SPENT
    stalled: bool = False

    @property
    def gap(self):
        return self.gold_gap if self.passed else self.ordinary_gap

    @property
    def near(self):
        return self.daily and self.reach == goal_shortlist.CLOSE and self.gap is not None and 0 < self.gap <= NEAR

    @property
    def distant(self):
        return self.reach >= goal_shortlist.LONG

    @property
    def daily(self):
        """The single gate used by the front page, warm-up, session, checklist and letters."""
        return not self.distant and not self.stalled

    @property
    def routine(self):
        return self.daily and (self.aim is None or self.aim <= ROUTINE_STEP)


def _distance(reach, gap):
    """Reward, habit and rotation break ties only within the same evidence and distance band."""
    if reach == goal_shortlist.CLOSE:
        step = 0 if gap <= 1_000 else 1 if gap <= 2_500 else 2
        return 0, step, reach
    # A badge, play or crown has no comparable point gap. It can never be called “almost there”.
    if gap is None:
        step = {goal_shortlist.READY: 0, goal_shortlist.STRETCH: 1}.get(reach, 2)
    else:
        step = 2 if gap > ROUTINE_STEP else int(gap > 10_000)
    return 1, step, reach


def remaining(bonus):
    if not bonus or 'progress' not in bonus or bonus['progress'].get('incomplete'):
        return False, ()
    progress = bonus['progress']
    done = bonus['extras'] | progress['reached']
    gold = 'three_golds' not in done and len(progress['gold']) == 2
    levels = (() if 'three_levels' in done else
              tuple(key for key in goal_levels.LEVELS if key not in progress['levels']))
    return gold, levels


def _suggest(row, grant, now, facts, bonus, observed):
    spec = json.loads(row['spec'])
    if not goal_rewards.counts(spec) or not spec.get('action') or spec['category'] == 'commission':
        return None
    baseline, current = (json.loads(row[field]) for field in ('baseline', 'observation'))
    if not (baseline and current and delivered(row, spec, baseline, now)
            and authorized(grant, current, observed=observed) and current['publication'] == grant.publication_id
            and current['sequence'] == grant.sequence and current['chart'] == spec['chart']
            and evidence._same_player(baseline, current) and evidence._complete_counters(baseline)
            and evidence._complete_counters(current) and evidence.source_time(current['syncedAt']).timestamp() <= now
            and current.get('counterResetSequence', 0) <= baseline['sequence']
            and source_interval_delta(baseline, current, grant.player_id) is not None):
        return None
    passed = row['status'] == 'completed'
    # Completed ordinary goals remain valid gold upgrades. Current standing
    # alone cannot tell whether specialist gold was already earned in the past.
    if passed != (row['id'] in facts) or facts.get(row['id']):
        return None
    values = practice_progress.projection(dict(row, spec=spec, baseline=baseline, observation=current),
                                          publication=grant.publication_id, grant=grant)
    kind = spec['category']
    module = (spec.get('predicate') or {}).get('module')
    reading, score = values['current'], evidence.goal_measurement(spec, current, 'high_score')
    if kind == 'discovery':
        if not passed and not evidence.known_unplayed(current):
            return None
    elif module in ('pb', 'flag', 'crown'):
        if values['met'] is not passed:
            return None
    elif kind != 'specialist' or score is None:
        return None
    if passed and (goal_rewards.standing(spec, current) or kind == 'discovery' and not current['record']['stage_cnt']):
        return None
    line = goal_levels.gold_score(spec['action'])
    if module in ('flag', 'pb') and (line is None or score is None):
        return None
    ordinary_gap = None
    if module == 'pb' and not passed:
        ordinary_gap = spec['predicate']['lifecycle']['threshold'] - score
        if ordinary_gap <= 0:
            return None
    # A first play earns gold with a badge. Its card may be a score goal, but that line is not its own.
    gold_gap = (max(0, line - score) if line is not None and score is not None and kind != 'discovery' else None)
    level = goal_rewards.level(spec)
    gold_needed, missing = remaining(bonus)
    adds_gold = gold_needed and spec['chart'] not in bonus['progress']['gold']
    adds_level = len(missing) == 1 and level in missing
    fresh = goal_shortlist.fresh_prediction(spec, row['started_at'], now, grant.catalog_revision)
    golden = goal_shortlist.reach(spec, current, gold=True, fresh=fresh)
    plain = golden if passed else goal_shortlist.reach(spec, current, gold=False, fresh=fresh)
    if plain == goal_shortlist.SPENT:
        return None
    # Rank the next real step. A distant gold line never makes a nearby ordinary one less attractive.
    # For a badge the score line is a constraint, not evidence that the badge was earned.
    aim = gold_gap if passed else ordinary_gap
    if not passed and module == 'flag':
        aim = max(0, spec['action']['target'] - score) or None
    can_combine = golden < goal_shortlist.LONG and _distance(golden, gold_gap) <= _distance(plain, aim)
    weight = int(adds_level) + 2 * int(adds_gold and can_combine)
    before, after = baseline['record'], current['record']
    tries, gained = max(0, after['stage_cnt'] - before['stage_cnt']), goal_shortlist.gained(before, after)
    return Suggestion(row['id'], row['started_at'], spec['chart'], level, spec, passed, reading, score,
                      ordinary_gap, line, gold_gap,
                      adds_gold, adds_level, goal_shortlist.lane(spec, current), plain, weight, aim,
                      tries, gained, max(0, after['high_score'] - before['high_score']), golden,
                      tries >= REST_TRIES and not gained)


def _pause_after_progress(conn, grant, now, choices, observed):
    """One early PB need not pin a goal on the front forever. Probe at most five recent play edges."""
    charts = {item.chart for item in choices if item.gained and item.tries > REST_TRIES}
    if not charts:
        return choices
    probe = ('SELECT id FROM (SELECT id FROM practice_event '
             "WHERE player=? AND chart=? AND kind='play' ORDER BY id DESC LIMIT ?) recent")
    args = [arg for chart in charts for arg in (grant.player_id, chart, REST_TRIES)]
    stalled = set()
    query = _FACTS + 'e.id IN (' + ' UNION ALL '.join(probe for _ in charts) + ')'
    for row in conn.execute(query, (grant.player_id, *args)):
        chart = row['chart']
        if chart in stalled:
            continue
        fact = verify(row, conn=conn, grant=grant, now=now)
        if not fact or not evidence._complete_counters(fact.previous):
            continue
        before, current = fact.previous, observed[chart]
        if (evidence._same_player(before, current)
                and (source_interval_delta(before, current, grant.player_id) or 0) >= REST_TRIES
                and not goal_shortlist.gained(before['record'], current['record'])):
            stalled.add(chart)
    return [replace(item, stalled=True) if item.chart in stalled and item.tries > REST_TRIES else item
            for item in choices]


def _warmups(choices, catalog):
    """Known charts first, then easy ones. An easier goal is worth two stars, so neither rules alone."""
    def key(item):
        gap = item.aim if item.aim is not None else float('inf')
        return (not item.score, _stars(item, catalog) + 2 * goal_levels.LEVELS.index(item.level),
                _distance(item.reach, item.aim), gap, -item.number)
    return sorted((item for item in choices if item.routine and item.level != 'stretch'), key=key)


def _stars(item, catalog):
    return (catalog[item.chart].stars if catalog else item.spec['action'].get('stars')) or 10


def _order(choices, now, *, prior=None, preferences=('均衡', '均衡')):
    """Reach before reward. Rewards only decide between goals that are equally realistic."""
    tries = Counter()
    focus, intensity = preferences
    preferred = CONFIG['focus'].get(focus)
    strength = {'轻松': 'daily', '挑战': 'stretch'}.get(intensity)
    attempts = Counter()
    for item in choices:
        if item.daily:
            key = item.chart, item.lane
            attempts[key] = max(attempts[key], item.tries)
    for (_, lane), count in attempts.items():
        tries[lane] += count
    top = tries.most_common(2)
    habit = top[0][0] if top and top[0][1] > (top[1][1] if len(top) > 1 else 0) else None

    def tier(item):
        return (not item.daily, item.distant, item.stalled, item.distant and not item.gained,
                _distance(item.reach, item.aim))

    def resting(item):
        # Someone returning after a break has not been ignoring these goals.
        return prior is None and not item.tries and now - item.started >= REST_AFTER

    def group(item):
        return (*tier(item), -item.bonus if item.daily else 0,
                prior is not None and item.started > prior, resting(item),
                preferred is not None and item.spec['category'] != preferred,
                strength is not None and item.level != strength, item.lane != habit)

    def key(item):
        gap = item.aim if item.aim is not None else float('inf')
        return (*group(item), gap, item.passed, -item.number)

    ranked = sorted(choices, key=key)
    if not ranked:
        return ranked
    # Nothing newer to offer: let the untouched goals take turns, a week each.
    if resting(ranked[0]):
        head = group(ranked[0])
        same = [item for item in ranked if group(item) == head]
        turn = now // (7 * DAY) % len(same)
        ranked = same[turn:] + same[:turn] + ranked[len(same):]
    # Within a tier the best of every kind comes before the second of any.
    seen, spread = Counter(), []
    for place, item in enumerate(ranked):
        spread.append((tier(item), seen[tier(item), item.lane], place, item))
        seen[tier(item), item.lane] += 1
    return [item for *_, item in sorted(spread, key=lambda row: row[:3])]


def _load(conn, grant, now, bonus, catalog, *, ids=None):
    player = grant.player_id
    if ids is None:
        ids = goal_shortlist.read(conn, player)
    if not ids:
        return ()
    # Bound the computed join keys before looking up observations. Under
    # PostgreSQL RLS an inline JSON extraction prevents an index seek.
    query = """WITH picked AS (
                SELECT t.*,json_extract(t.spec,'$.chart') AS observed_chart FROM practice_target t
                WHERE t.player=? AND t.id IN (""" + ','.join('?' for _ in ids) + """) LIMIT ?)
               SELECT t.*,o.observation,x.action AS sent_action,x.at AS sent_at,
               d.reason AS sync_reason,d.at AS sync_at
               FROM picked t JOIN practice_observation o
               ON o.player=t.player AND o.chart=t.observed_chart """ + RECEIPT_JOIN
    rows = conn.execute(query, (player, *ids, len(ids))).fetchall()
    observed = evidence.capture_many(grant, {row['observed_chart'] for row in rows}) if rows else {}
    complete = {row['id'] for row in rows if row['status'] == 'completed'}
    facts = {}
    for fact in goal_rewards.display_facts(conn, player, targets=complete) or ():
        facts[fact['target']] = facts.get(fact['target'], False) or fact['gold']
    choices = []
    for row in rows:
        try:
            choice = _suggest(row, grant, now, facts, bonus, observed)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError):
            # Partial historic receipts can never support a personalized claim.
            continue
        if choice and (catalog is None or choice.chart in catalog):
            choices.append(choice)
    return _pause_after_progress(conn, grant, now, choices, observed)


def _valid(grant, items):
    statuses = candidates.action_statuses(grant, (item.spec['action'] for item in items))
    return [item for item in items if not candidates.invalid_reason(item.spec, grant, statuses)]


def by_id(conn, grant, now, ids, catalog):
    """Explicitly requested goals (including long challenges) get the same receipt and visibility checks."""
    choices = _load(conn, grant, now, None, catalog, ids=ids)
    return {item.number: item for item in _valid(grant, choices)} if choices else {}


def _nothing(conn, player):
    """A first recommendation may hold only basic practice, which has no line to aim for yet."""
    held = conn.execute('SELECT status,spec FROM practice_target WHERE player=? ORDER BY id DESC LIMIT 12',
                        (player,)).fetchall()
    if not held:
        return 'new'
    return 'basic' if any(status in ('offered', 'accepted') and json.loads(spec).get('kind') == 'explore'
                          for status, spec in held) else 'none'


def _reason(items):
    return '' if items[0].daily else 'rest' if items[0].stalled else 'far'


def select(conn, grant, now, bonus, *, warmup=False, single=False, prior=None, catalog=None, preferences=None):
    if warmup:
        # Warming up is not about the weekly extras, and it must not depend on where it is asked.
        item = session(conn, grant, now, None, catalog=catalog, preferences=preferences).warmup
        return _choices((item,) if item else (), '' if item else _nothing(conn, grant.player_id))
    ranked = _order(_load(conn, grant, now, bonus, catalog), now, prior=prior,
                    preferences=preferences or settings(conn, grant.player_id))
    near = [item for item in ranked if item.daily]
    far = [item for item in ranked if not item.daily]
    if single:
        # The front shows just one choice. Only re-open more receipts if
        # the first choice was revoked or is no longer visible.
        for group in (near[:1], near[1:]):
            valid = _valid(grant, group) if group else ()
            if valid:
                return _choices(valid[:1])
        other = _valid(grant, far) if far else ()
        return _choices((), _reason(other) if other else _nothing(conn, grant.player_id))
    unique = {}
    for item in _valid(grant, near + far) if ranked else ():
        unique.setdefault(item.chart, item)
    items = tuple(unique.values())
    return _choices(items, _reason(items) if items else _nothing(conn, grant.player_id))


def session(conn, grant, now, bonus, *, catalog=None, exclude=(), preferences=None):
    choices = [item for item in _load(conn, grant, now, bonus, catalog)
               if item.daily and item.chart not in exclude]
    choices = _valid(grant, choices) if choices else ()
    ranked, used = _order(choices, now, preferences=preferences or settings(conn, grant.player_id)), set()

    def pick(items):
        item = next((item for item in items if item.chart not in used), None)
        if item:
            used.add(item.chart)
        return item
    carry = pick(item for item in ranked if item.routine and (item.tries or item.passed))
    hard = [item for item in ranked if item.level == 'stretch' and item.chart not in used]
    easy = [item for item in _warmups(choices, catalog) if item.chart not in used]
    # The best challenge that leaves an equally easy or easier chart to warm up on.
    known = [item for item in easy if item.score]
    pairs = ((warm, item) for pool in (known, easy) for item in hard for warm in pool
             if warm.chart != item.chart and _stars(warm, catalog) <= _stars(item, catalog))
    warmup, challenge = next(pairs, (None, None))
    challenge = challenge or pick(hard)
    if challenge:
        used.add(challenge.chart)
    return Session(warmup or pick(easy), carry, challenge)
