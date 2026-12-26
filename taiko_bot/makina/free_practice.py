"""Attendance decisions independent of recommendation issuance.

Only adjacent source receipts enter here. For an undated positive change we
keep what the counters prove, without guessing a week or earning a goal.
"""
from taiko_bot.portfolio.crown import FIELDS
from taiko_bot.portfolio.outcomes import source_interval_delta
from . import continuous_evidence as proof, evidence
from .release_calendar import ANCHOR


def first(previous, current, play):
    """Absence alone proves nothing. Require a native one-play total and an actual fresh play."""
    if current['source'] != 'wahlap' or current['record'].get('stage_cnt') != 1:
        return False
    if evidence.known_unplayed(previous):
        return True
    return bool(previous['state'] == 'missing' and not previous.get('counterFloor')
                and not previous.get('incompleteHistory')
                and play.get('occurred_at') and play['occurred_at'] > proof._stamp(previous['syncedAt']))


def spec(grant, previous, current, play):
    chart = current['chart']
    debut = first(previous, current, play)
    behavior = 'discovery' if debut else 'replay'
    return dict(origin='self', chart=chart, raw_chart=current.get('rawChart'), source=current['source'],
                family=chart.partition(':course:')[0], title=grant.titles.get(chart) or chart,
                category=behavior, behavior_category=behavior, kind='first' if debut else 'play',
                before=None, after=None, goal='自主练习', predicate=None, action=None)


def attendance(previous, current, started_at, now):
    if (started_at < ANCHOR - 1 or not evidence._child(previous, current)
            or not evidence._identified(previous) or not evidence._complete_counters(current)
            or not evidence._same_player(previous, current) or previous['fingerprint'] == current['fingerprint']
            or previous['state'] == 'missing' and previous.get('counterFloor')):
        return None
    play = proof.attendance(previous, current, started_at, now)
    if play is not None or current['source'] != 'wahlap':
        return play
    lower, upper = (proof._stamp(row['syncedAt']) for row in (previous, current))
    if lower is None or upper is None or not lower < upper <= now:
        return None
    if previous['state'] == 'missing':
        # A previously absent chart may have a history. A fresh native
        # last-play clock proves only that endpoint, never its earlier plays.
        at = proof._stamp(current.get('lastPlayAt'))
        if at and max(lower, started_at) < at <= upper and current['record']['stage_cnt'] > 1:
            return dict(proof._fact(previous, current, occurred=at, lower=lower, upper=at),
                        delta=None, evidence='latest_play_only')
        return None
    if current.get('lastPlayAt') is not None or not evidence._complete_counters(previous) or lower < ANCHOR:
        return None
    delta = source_interval_delta(previous, current, current['player'])
    if not delta or any(current['record'][key] - previous['record'][key] > delta for key in FIELDS.values()):
        return None
    # Synchronization is not an arcade clock, including when both reads
    # happened this week. Keep the interval for permanent facts alone.
    return dict(proof._fact(previous, current, lower=lower, upper=upper, grade='B'),
                delta=delta, attribution='observed_change_only', reward_week=None)


def growth(play_spec, previous, current, started_at, play):
    if play['delta'] is None or previous.get('incompleteHistory'):
        return
    # An earlier read can predate the first visit. The latest timed play
    # still counts, but the PB of several plays can fall anywhere in the
    # interval. Keep the actual lower bound and never move it to the visit.
    since = started_at
    if (play['delta'] > 1 and current['source'] == 'wahlap'
            and play['interval_start'] is not None and play['interval_start'] >= ANCHOR):
        since = min(started_at, play['interval_start'])
    yield from proof.growth_facts(play_spec, previous, current, since, play)
