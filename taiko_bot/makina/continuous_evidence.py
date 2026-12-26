"""Separate attendance from achievement causality; no reward/claim clock attribution."""
from . import evidence
from .release_calendar import ANCHOR
from .reward_weeks import interval_week, week_start
from taiko_bot.portfolio.outcomes import source_interval_delta
from taiko_bot.portfolio.crown import FIELDS as CROWN_FIELDS


def _stamp(value):
    clock = evidence.source_time(value)
    return int(clock.timestamp()) if clock is not None else None


def _fact(previous, current, *, occurred=None, lower=None, upper=None, grade='A'):
    week = week_start(occurred) if occurred is not None else interval_week(lower, upper)
    return dict(grade=grade, occurred_at=occurred, interval_start=lower, interval_end=upper,
                reward_week=week, previous=previous['publication'], publication=current['publication'],
                attribution='trusted_play_clock' if occurred is not None else
                            'bounded_same_week' if week is not None else 'ambiguous_cross_week')


def attendance(previous, current, started_at, now):
    """Confirm at least one new play. A latest-play clock never dates all plays."""
    if not evidence._child(previous, current):
        return None
    return endpoint_attendance(previous, current, started_at, now)


def endpoint_attendance(previous, current, started_at, now):
    """Two durable native observations can prove attendance without intermediate receipts.

    Source clocks, monotone counters and identity still have to prove a new play;
    this never invents a parent edge or dates a multi-play goal by its last play.
    """
    if (type(previous.get('sequence')) is not int or type(current.get('sequence')) is not int
            or previous['sequence'] >= current['sequence'] or previous['publication'] == current['publication']):
        return None
    first = (previous.get('state') == 'missing' and previous.get('source') == 'wahlap'
             and not previous.get('counterFloor') and evidence._identified(previous)
             and current['record'].get('stage_cnt') == 1)
    if (not evidence._complete_counters(current) or not evidence._same_player(previous, current)
            or previous['fingerprint'] == current['fingerprint']
            or not (first or evidence._complete_counters(previous))):
        return None
    start, end = _stamp(previous['syncedAt']), _stamp(current['syncedAt'])
    if start is None or end is None or not start < end <= now:
        return None
    delta = 1 if first else source_interval_delta(previous, current, current['player'])
    if delta is None or delta <= 0 or (not first and any(
            current['record'][key] - previous['record'][key] > delta for key in CROWN_FIELDS.values())):
        return None
    if current['source'] == 'hiroba':
        lower = _stamp(previous.get('captureStart'))
        if (not previous.get('freshChartSnapshot') or not evidence._fresh_capture(previous, current)
                or lower is None or not started_at < lower <= start):
            return None
        return dict(_fact(previous, current, lower=lower, upper=end, grade='B'), delta=delta)
    occurred, prior_play = _stamp(current.get('lastPlayAt')), _stamp(previous.get('lastPlayAt'))
    if (occurred is None or not started_at < occurred <= end
            or (prior_play is not None and occurred <= prior_play)
            or (occurred <= start and (prior_play is None or delta != 1))):
        return None
    return dict(_fact(previous, current, occurred=occurred, lower=start, upper=occurred), delta=delta)


def after_start(play, started_at):
    if play['occurred_at'] is not None:
        return play['occurred_at'] > started_at
    return play['interval_start'] is not None and play['interval_start'] > started_at


def achievement(spec, baseline, previous, current, started_at, play):
    """A multi-play score/crown transition has an interval, never a last-play timestamp."""
    if play is None or not after_start(play, started_at) or not evidence._same_player(baseline, current):
        return None
    behavior = spec.get('behavior_category', spec['category'])
    if behavior == 'discovery':
        if not evidence.known_unplayed(baseline) or current['record']['stage_cnt'] != 1:
            return None
        return dict(play)
    if behavior in ('replay', 'specialist'):
        return dict(play)
    if behavior not in ('score_growth', 'crown') or play['delta'] < 1:
        return None
    if (evidence._met(spec, baseline) is not False or evidence._met(spec, previous) is not False
            or evidence._met(spec, current) is not True):
        return None
    proof = change_proof(previous, current, started_at, play)
    if proof is None:
        return None
    if behavior == 'crown':
        proof['crowns'] = [i for i, field in enumerate(CROWN_FIELDS.values(), 1)
                           if previous['record'][field] == 0 and current['record'][field] > 0]
    return proof


def change_proof(previous, current, started_at, play):
    """Date a true cumulative transition only as precisely as its causal evidence."""
    if play.get('attribution') == 'observed_change_only':
        return dict(play)
    if current['source'] == 'wahlap' and play['delta'] == 1:
        return dict(play)
    lower = play['interval_start'] if current['source'] == 'hiroba' else _stamp(previous['syncedAt'])
    upper = _stamp(current['syncedAt'])
    if lower is None or lower < started_at:
        return None
    return dict(_fact(previous, current, lower=lower, upper=upper, grade='B'), delta=play['delta'])


def growth_facts(spec, previous, current, started_at, play):
    """Actual PB/rank/crown growth continues after goals complete or the budget fills."""
    if play['delta'] is None or previous.get('incompleteHistory'):
        return
    # A verified interval may start before a visit or goal issuance.
    # Keep the original bounds for personal milestones. The independent
    # achievement and gold checks still require their own issuance time.
    if (play['delta'] > 1 and current['source'] == 'wahlap' and evidence._child(previous, current)
            and play['interval_start'] is not None and play['interval_start'] >= ANCHOR):
        started_at = min(started_at, play['interval_start'])
    proof = change_proof(previous, current, started_at, play)
    if proof is None:
        return
    before, after = previous['record'], current['record']
    # A native one-play total with a fresh timestamp can prove first
    # milestones without ever manufacturing an all-zero observation.
    debut = (current['source'] == 'wahlap' and after['stage_cnt'] == 1 and play['delta'] == 1
             and (evidence.known_unplayed(previous) or previous['state'] == 'missing'))
    for field, kind, module in [('high_score', 'pb', 'pb'), ('best_score_rank', 'flag', 'flag')]:
        if kind == 'flag' and after[field] < 2:
            continue  # Both 0 and 1 mean no badge. The first score badge is rank 2.
        if kind == 'flag' and current['source'] == 'hiroba':
            from sakura_taiko_core.parser.hiroba import BADGE_NAME_TO_RANK
            if any(BADGE_NAME_TO_RANK.get(item.get('sourceBadge')) != item['record'][field]
                   for item in (previous, current)):
                continue
        if ((type(before.get(field)) is int and before[field] > 0 and after[field] > before[field])
                or (kind == 'flag' and after[field] > 0 and (debut or before.get(field) == 0))):
            actual = dict(spec, category='score_growth', behavior_category='score_growth', kind=kind,
                          origin_action=spec.get('action'), action=None, before=None, after=None,
                          goal='个人最佳分数真实提升' if kind == 'pb' else '成绩等级真实提升',
                          predicate=dict(module=module, kind=kind, lifecycle=dict(field=field, threshold=after[field])))
            yield 'growth-'+kind, actual, dict(proof)
    before_stage, after_stage = (0 if debut else evidence.crown_stage(previous)), evidence.crown_stage(current)
    # Some feeds have disjoint counters. A first DF proves all lesser
    # milestones, a later first non-FC clear cannot award them again.
    if before_stage is not None and after_stage is not None and after_stage > before_stage:
        crowns = list(range(before_stage + 1, after_stage + 1))
        kind, field = list(CROWN_FIELDS.items())[max(crowns)-1]
        actual = dict(spec, category='crown', behavior_category='crown', kind='milestone',
                      origin_action=spec.get('action'), action=None, before=before_stage, after=after_stage, goal='皇冠真实成长',
                      predicate=dict(module='crown', kind=kind, lifecycle=dict(field=field, threshold=1)))
        yield 'growth-crown', actual, dict(proof, crowns=crowns)
