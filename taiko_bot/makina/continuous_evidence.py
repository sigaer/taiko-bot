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
             and current['record'].get('stage_cnt') == 1
             and evidence.score_consistent(previous, current))
    if (not evidence._complete_counters(current) or not evidence._same_player(previous, current)
            or previous['fingerprint'] == current['fingerprint']
            or not (first or evidence._complete_counters(previous))):
        return None
    start, end = _stamp(previous['syncedAt']), _stamp(current['syncedAt'])
    if start is None or end is None or not start < end <= now:
        return None
    delta = 1 if first else source_interval_delta(previous, current, current['player'])
    if delta is None and evidence.reconfirmed_score(previous, current):
        delta = 1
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


def met_before_delivery(spec, baseline, current, started_at):
    """A later upload can contain an achievement already present at delivery.

    Only use a clock as a negative bound. A PB clock cannot date a crown
    or an unchanged score. Hiroba's capture is never an exact play time.
    """
    if (spec['behavior_category'] not in ('score_growth', 'crown')
            or baseline['sequence'] >= current['sequence']
            or not evidence.same_source_chart(baseline, current)
            or not evidence._complete_counters(current)):
        return False
    clocks = [_stamp(current.get('syncedAt'))]
    if current['source'] == 'wahlap':
        clocks.append(_stamp(current.get('lastPlayAt')))
        if (spec['behavior_category'] == 'score_growth'
                and current['record']['high_score'] > (baseline['record'].get('high_score') or 0)):
            clocks.append(_stamp(current.get('bestAt')))
    # A metadata correction may retain the previous play clock. It is
    # not a play that completed the goal before the card was sent.
    return (any(t is not None and t <= started_at for t in clocks)
            and evidence._met(spec, current) is True
            and (source_interval_delta(baseline, current, current['player']) or 0) > 0)


def achievement(spec, baseline, previous, current, started_at, play):
    """Keep a pass and its grade in one fact, even when their clocks differ."""
    result = _ordinary(spec, baseline, previous, current, started_at, play)
    if result is None:
        return None
    from . import goal_rewards
    # Attending a specialist session needs a play. Its extra grade needs
    # a new score. Likewise a crown can be dated without dating a new badge.
    if (_needs_score(spec, current) and spec.get('behavior_category', spec['category']) != 'score_growth'
            and goal_rewards.gold(spec, previous, current)):
        bonus = score_proof(previous, current, started_at, play, issued=True)
        if bonus is None:
            result['gold_clock'] = False
        elif any(result[k] != bonus[k] for k in SCORE_CLOCK):
            result['gold_clock'] = {key: bonus[key] for key in SCORE_CLOCK}
    return result


SCORE_CLOCK = ('grade', 'occurred_at', 'interval_start', 'interval_end', 'reward_week')


def _ordinary(spec, baseline, previous, current, started_at, play):
    """A multi-play score/crown transition has an interval, never a last-play timestamp."""
    if play is None or not after_start(play, started_at) or not evidence._same_player(baseline, current):
        return None
    behavior = spec.get('behavior_category', spec['category'])
    if behavior == 'discovery':
        if not evidence.known_unplayed(baseline) or current['record']['stage_cnt'] != 1:
            return None
        return dict(play)
    if (behavior == 'specialist' and not evidence._child(previous, current)
            and play['delta'] > 1 and (play['occurred_at'] or 0) >= ANCHOR):
        # A durable endpoint proves attendance at the last play. A
        # missing intervening Publication may already have completed
        # this one-time target. Keep the full possible attainment range.
        lower = max(started_at, play['interval_start'])
        return dict(_fact(previous, current, lower=lower, upper=play['occurred_at'], grade='B'),
                    delta=play['delta'])
    if behavior in ('replay', 'specialist'):
        return dict(play)
    if behavior not in ('score_growth', 'crown') or play['delta'] < 1:
        return None
    if (evidence._met(spec, baseline) is not False or evidence._met(spec, previous) is not False
            or evidence._met(spec, current) is not True):
        return None
    if behavior == 'score_growth':
        if evidence.passed_score_floor(spec, previous):
            return None
        return score_proof(previous, current, started_at, play, issued=True)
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


def score_proof(previous, current, started_at, play, *, issued=False):
    """Never let an adjacent play clock silently move a PB across a week.

    A single play with two different valid source clocks has bounded
    evidence. Multiple plays still use the full observation interval.
    A target cannot claim a change already present before its issuance.
    """
    if not evidence.score_consistent(previous, current, since=started_at if issued else None):
        return None
    best = _stamp(current.get('bestAt'))
    changed = current['record']['high_score'] > (previous['record'].get('high_score') or 0)
    proof = change_proof(previous, current, started_at, play)
    if (proof is None and issued and changed and current['source'] == 'wahlap'
            and best is not None and play['occurred_at'] is not None
            and started_at < best <= play['occurred_at']):
        # A delivery between two observations cannot date all the plays.
        # A dated higher PB after delivery *can* establish the new score.
        # Retain the conservative range, including a possible week boundary.
        return dict(_fact(previous, current, lower=started_at, upper=_stamp(current['syncedAt']),
                          grade='B'), delta=play['delta'])
    if (proof and play['delta'] == 1 and play['occurred_at'] is not None
            and best is not None and changed and best < play['occurred_at']):
        return dict(_fact(previous, current, lower=best, upper=play['occurred_at'], grade='B'), delta=1)
    return proof


def _needs_score(spec, current):
    behavior = spec.get('behavior_category', spec['category'])
    return behavior in ('score_growth', 'specialist') or (
        behavior in ('crown', 'discovery') and not current['record'].get('dondaful_combo_cnt'))


def gold_proof(spec, previous, current, started_at, play):
    if _needs_score(spec, current):
        return score_proof(previous, current, started_at, play, issued=True)
    return change_proof(previous, current, started_at, play)


def growth_facts(spec, previous, current, started_at, play):
    """Actual PB/rank/crown growth continues after goals complete or the budget fills."""
    if play['delta'] is None or previous.get('incompleteHistory'):
        return
    independent = spec.get('origin') == 'self'
    score_allowed = not independent or evidence.score_consistent(previous, current, since=started_at)
    # A verified interval may start before a visit or goal issuance.
    # Keep the original bounds for personal milestones. The independent
    # achievement and gold checks still require their own issuance time.
    if (play['delta'] > 1 and current['source'] == 'wahlap' and evidence._child(previous, current)
            and play['interval_start'] is not None and play['interval_start'] >= ANCHOR):
        started_at = min(started_at, play['interval_start'])
    proof = change_proof(previous, current, started_at, play)
    before, after = previous['record'], current['record']
    # A native one-play total with a fresh timestamp can prove first
    # milestones without ever manufacturing an all-zero observation.
    debut = (current['source'] == 'wahlap' and after['stage_cnt'] == 1 and play['delta'] == 1
             and (evidence.known_unplayed(previous) or previous['state'] == 'missing'))
    score = score_allowed and score_proof(previous, current, started_at, play, issued=proof is None)
    changes = [('high_score', 'pb', 'pb'), ('best_score_rank', 'flag', 'flag')]
    for field, kind, module in (changes if score else ()):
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
            yield 'growth-'+kind, actual, dict(score)
    if proof is None:
        return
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
