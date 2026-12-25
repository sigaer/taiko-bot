"""Choose among delivered, still authorized continuous goals. Does not issue or mutate recommendations."""
from dataclasses import dataclass
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.outcomes import source_interval_delta
from . import candidates, evidence, goal_rewards, goal_shortlist, practice_progress
from .shared_experience_evidence import authorized, delivered
from .shared_experience_query import RECEIPT_JOIN

NEAR = 5_000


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

    @property
    def gap(self):
        return self.gold_gap if self.passed else self.ordinary_gap

    @property
    def near(self):
        return self.gap is not None and 0 < self.gap <= NEAR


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
    gold_gap = max(0, line - score) if line is not None and score is not None else None
    level = goal_rewards.level(spec)
    gold_needed, missing = remaining(bonus)
    return Suggestion(row['id'], row['started_at'], spec['chart'], level, spec, passed, reading, score,
                      ordinary_gap, line, gold_gap,
                      gold_needed and spec['chart'] not in bonus['progress']['gold'],
                      len(missing) == 1 and level in missing)


def _rank(item, warmup):
    # Only compare distances in points. A badge, crown or attendance isn't a score gap.
    weight = 2 * item.adds_gold + item.adds_level
    return (goal_levels.LEVELS.index(item.level) if warmup else 0, -weight, not item.near,
            item.gap if item.gap is not None else float('inf'), item.passed, -item.number)


def select(conn, grant, now, bonus, *, warmup=False, single=False, prior=None, catalog=None):
    player = grant.player_id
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
    gold, missing = remaining(bonus)
    if not warmup and (gold or len(missing) == 1):
        choices = [item for item in choices if item.adds_gold or item.adds_level]
    if not choices:
        return ()
    choices.sort(key=lambda item: (prior is not None and item.started > prior, _rank(item, warmup)))
    # The front shows just one choice. Only re-open all receipts for the
    # actual list or if the first choice was revoked or is no longer visible.
    groups = (choices[:1], choices[1:]) if single else (choices,)
    unique = {}
    for group in groups:
        if not group:
            continue
        statuses = candidates.action_statuses(grant, (item.spec['action'] for item in group))
        for item in group:
            if not candidates.invalid_reason(item.spec, grant, statuses):
                if single:
                    return (item,)
                unique.setdefault(item.chart, item)
    return tuple(unique.values())
