"""Recheck a continuous fact without claiming, dating or revaluing any rewards."""
from dataclasses import dataclass
import json

from . import practice_revision
from taiko_bot.portfolio.crown import FIELDS
from . import continuous_evidence as proof
from . import continuous_targets, endpoint_recovery, evidence, free_practice, goal_rewards
from .reward_weeks import interval_week

DAY = 86400


def long_days(started_at, occurred_at, interval_start, interval_end):
    """Minimum *elapsed* days from delivery. An observation clock alone proves nothing."""
    if type(started_at) is not int or started_at <= 0:
        return None
    earliest = occurred_at
    if occurred_at is not None and interval_end is not None and (
            type(interval_end) is not int or type(occurred_at) is not int or occurred_at > interval_end):
        return None
    if earliest is None:
        if (type(interval_start) is not int or type(interval_end) is not int
                or interval_start >= interval_end):
            return None
        earliest = interval_start
    if type(earliest) is not int or earliest - started_at < 30 * DAY:
        return None
    return (earliest - started_at) // DAY


@dataclass(frozen=True, slots=True)
class Fact:
    id: int
    kind: str
    chart: str
    target_id: int | None
    observed_at: int
    occurred_at: int | None
    interval_start: int | None
    interval_end: int | None
    reward_week: int | None
    spec: dict
    previous: dict
    current: dict
    baseline: dict
    started_at: int
    gold: bool
    crown: str | None

    # A specialist session and the score that earned its grade can have
    # different time bounds even when both were in a single Publication.
    pass_week: int | None = None
    days: int | None = None
    ordinary_week: int | None = None
    standing_only: bool = False


def authorized(grant, current, *, observed=None, archive=False):
    """Restrict a validated score observation to this lease and current shelf."""
    chart = current['chart']
    if not (grant.lineage == (grant.source, grant.player_id, ())
            and (current['player'], current['source'], current['binding']) ==
                (grant.player_id, grant.source, grant.binding_observation)
            and evidence.available_chart(grant, current, archive=archive)
            and type(current['sequence']) is int and current['sequence'] <= grant.sequence):
        return False
    if current['sequence'] < grant.sequence:
        return True
    if (current['publication'] != grant.publication_id
            or current['fingerprint'] != (getattr(grant, 'score_object', None) or grant.fingerprint)):
        return False
    # A correct publication id by itself is not a score. Check the endpoint
    # against the source rows of this very grant, excluding derived floors.
    if observed is None:
        observed = evidence.capture_many(grant, (chart,))
    live = observed.get(chart)
    # Receipts signed by earlier versions do not contain a PB clock.
    return bool(live and ('bestAt' not in current or 'bestAt' in live and live['bestAt'] == current['bestAt'])
                and all(live.get(key) == current.get(key)
                             for key in ('state', 'record', 'sourceCrown', 'sourceBadge', 'syncedAt', 'lastPlayAt')))


def delivered(row, spec, baseline, observed_at):
    """Only the original acknowledged action can start the clock, never a re-exposure."""
    action = spec['action']
    predicate = spec.get('predicate')
    if (not action or not action.get('actionId') or not action.get('batchId')
            or spec['source'] != baseline['source'] or spec['category'] != spec['behavior_category']
            or (not predicate and spec['category'] != 'discovery')
            or (predicate and any(action[k] != predicate[k] for k in ('module', 'kind', 'lifecycle')))
            or (predicate and predicate['module'] == 'pb' and
                (type(action.get('target')) is not int or action['target'] != predicate['lifecycle']['threshold']))):
        return False
    return (row['legacy_id'] is None and row['status'] in (*continuous_targets.ACTIVE, 'completed')
            and row['goal_key'] == continuous_targets.key(spec)
            and goal_rewards.counts(spec) and not evidence.accept_reason(spec, baseline)
            and action['chartId'] == spec['chart'] and action['publicationId'] == baseline['publication']
            and action['sequence'] == baseline['sequence'] and action['actionId'] == row['sent_action']
            and row['sent_at'] == row['started_at'] and row['sync_reason'] == 'synchronized'
            and type(row['sent_at']) is int and type(row['sync_at']) is int
            and 0 < row['sent_at'] <= row['sync_at'] <= observed_at)


def _replay(row, spec, detail, previous, current, baseline, initial):
    """Recompute the same causal proof that was required by settlement."""
    start, now, kind = row['started_at'], row['observed_at'], row['kind']
    if kind in ('goal', 'gold'):
        if (row['status'] != 'completed' or row['frozen'] != row['spec']
                or not delivered(row, spec, baseline, now)):
            return None
        if kind == 'goal':
            if row['initial_id'] != row['id'] or baseline != detail['goal_baseline']:
                return None
            if detail['attribution'] == 'current_goal_standing':
                if previous != baseline or not endpoint_recovery.standing(spec, baseline, current, start, now):
                    return None
                return dict(grade='B', occurred_at=None, interval_start=None, reward_week=None,
                            interval_end=int(evidence.source_time(current['syncedAt']).timestamp()),
                            attribution='current_goal_standing')
        elif (not initial or initial.kind != 'goal' or initial.gold or initial.id != row['initial_id']
              or initial.spec != spec or initial.target_id != row['target_id']
              or not evidence._same_player(initial.current, previous)
              or initial.id >= row['id'] or initial.current['sequence'] > previous['sequence']
              or not goal_rewards.upgraded(spec, previous, current)):
            return None
    elif row['target_id'] is not None:
        return None

    # A gap is never an invented parent edge. Multi-play B facts retain the
    # conservative interval even when the source proof came from two endpoints.
    independent = spec.get('origin') == 'self'
    if independent:
        if spec.get('action') or spec.get('origin_action') or row['target_id'] is not None:
            return None
        play = free_practice.attendance(previous, current, start, now)
        if kind == 'play' and play:
            behavior = 'discovery' if free_practice.first(previous, current, play) else 'replay'
            if spec['category'] != behavior or spec['behavior_category'] != behavior:
                return None
    elif evidence._child(previous, current):
        play = proof.attendance(previous, current, start, now)
    elif current['sequence'] > previous['sequence'] + 1 and (
            detail.get('evidence') == 'durable_source_endpoints' or row['grade'] == 'B'):
        play = proof.endpoint_attendance(previous, current, start, now)
    else:
        return None
    if not play:
        return None
    if kind == 'play':
        return play
    if kind == 'goal':
        return proof.achievement(spec, baseline, previous, current, start, play)
    if kind == 'gold':
        return proof.gold_proof(spec, previous, current, start, play)
    for name, actual, result in proof.growth_facts(spec, previous, current, start, play):
        if name == kind and spec['predicate'] == actual['predicate']:
            return result
    return None


_CLOCK = ('grade', 'occurred_at', 'interval_start', 'interval_end', 'reward_week')


def _original_start(conn, row, previous):
    """Older plays predate practice_start. A later card may have replaced the chart cursor.

    Probe the immutable passes on that exact chart. Only the original
    matching player, binding, raw chart and an earlier target baseline can
    restore the attendance boundary. This never creates a goal or a play.
    """
    for start, raw in conn.execute("""
            SELECT t.started_at,t.baseline FROM practice_event e
            JOIN practice_target t ON t.player=e.player AND t.id=e.target_id
            WHERE e.player=? AND e.chart=? AND e.kind='goal' AND t.started_at<=?
            ORDER BY t.started_at,t.id""", (row['player'], row['chart'], row['observed_at'])):
        base = json.loads(raw)
        if (evidence._identified(base) and evidence._same_player(base, previous)
                and (base['sequence'] < previous['sequence'] or
                     (base['sequence'] == previous['sequence'] and base['publication'] == previous['publication']))):
            return dict(row, started_at=start), base
    return row, None


def crown_change(kind, spec, detail):
    """Highest newly proven crown, even when the delivered goal asked only for a lower one."""
    if detail.get('attribution') == 'current_goal_standing' and detail.get('standing_only_by'):
        # A standing can confirm the goal. A metadata change may have
        # established this crown before the play that followed it.
        return None
    if kind != 'growth-crown' and not (kind == 'goal' and spec['category'] == 'crown'):
        return None
    previous, current = detail['previous_observation'], detail['current_observation']
    before, after = evidence.crown_stage(previous), evidence.crown_stage(current)
    if (before is None and kind == 'growth-crown' and current['source'] == 'wahlap'
            and previous['state'] == 'missing' and current['record']['stage_cnt'] == 1):
        before = 0
    if before is not None and after is not None and before < after:
        return tuple(FIELDS)[after - 1]
    return None


def _verify(row, grant, now, initial, conn, archive):
    spec = json.loads(row['spec'])
    if row['kind'] in ('goal', 'gold') and not goal_rewards.counts(spec):
        return None  # an auto-generated attendance alias is already represented by the play
    detail = json.loads(row['detail'])
    previous, current = detail['previous_observation'], detail['current_observation']
    if row['target_id'] is None and (spec.get('origin') == 'self' or 'practice_start' in detail):
        row = dict(row, started_at=detail['practice_start'])
        baseline = previous
    else:
        baseline = json.loads(row['baseline'])
        if (conn is not None and row['target_id'] is None and evidence._identified(baseline)
                and (baseline['sequence'] > previous['sequence'] or not evidence._same_player(baseline, previous))):
            row, baseline = _original_start(conn, row, previous)
            if baseline is None:
                return None
    if (type(row['started_at']) is not int or type(row['observed_at']) is not int
            or not 0 < row['started_at'] <= row['observed_at']
            or (now is not None and row['observed_at'] > now)
            or current['player'] != row['player'] or current['chart'] != row['chart']
            or spec['chart'] != row['chart'] or spec['source'] != current['source']
            or (spec.get('raw_chart') and spec['raw_chart'] != current['rawChart'])
            or not evidence._identified(baseline) or not evidence._same_player(baseline, current)
            or baseline['sequence'] > previous['sequence']
            or (baseline['sequence'] == previous['sequence'] and baseline['publication'] != previous['publication'])
            or (grant is not None and not authorized(grant, current, archive=archive))
            or current['publication'] != row['publication'] or detail['publication'] != row['publication']
            or previous['publication'] != detail['previous']
            or not practice_revision.valid(row, detail)):
        return None
    result = _replay(row, spec, detail, previous, current, baseline, initial)
    if (not result or any(result[k] != detail[k] or result[k] != row[k] for k in _CLOCK)
            or ('gold_clock' in detail or 'bestAt' in current) and result.get('gold_clock') != detail.get('gold_clock')
            or any(result.get(k) != detail.get(k) for k in ('attribution', 'delta', 'crowns'))):
        return None
    at, lower, upper, week = (row[k] for k in _CLOCK[1:])
    if row['kind'] == 'goal' and at is not None and detail['delta'] > 1:
        # A specialist pass uses attendance. That dates a latest play, not
        # the first success or a PB within the same multi-play observation.
        at = None
        week = interval_week(lower, upper)
        if lower < row['started_at']:
            lower = week = None
    pass_week = days = None
    if row['kind'] == 'goal':
        pass_week = week
        days = long_days(row['started_at'], at, lower, upper)
    gold = row['kind'] in ('goal', 'gold') and goal_rewards.confirmed(spec, detail)
    if gold and (clock := detail.get('gold_clock')):
        at, lower, upper, week = (clock[key] for key in _CLOCK[1:])
    crown = crown_change(row['kind'], spec, detail)
    if row['kind'] in ('growth-pb', 'growth-flag') and previous.get('counterFloor'):
        # After verifying the native proof, report only improvement over
        # the best already known. Never rewrite the stored observation.
        field = 'high_score' if row['kind'] == 'growth-pb' else 'best_score_rank'
        before = evidence.score_floor(previous, field)
        if before != previous['record'][field]:
            previous = dict(previous, record={**previous['record'], field: before})
    return Fact(row['id'], row['kind'], row['chart'], row['target_id'], row['observed_at'],
                at, lower, upper, week, spec, previous, current, baseline, row['started_at'], gold, crown,
                pass_week, days, row['reward_week'] if row['kind'] == 'goal' else None,
                result.get('attribution') == 'current_goal_standing' and bool(detail.get('standing_only_by')))


def verify(row, *, grant=None, now=None, initial=None, conn=None, archive=False):
    """A malformed or incomplete legacy fact must not suppress unrelated evidence."""
    try:
        return _verify(row, grant, now, initial, conn, archive)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
        return None
