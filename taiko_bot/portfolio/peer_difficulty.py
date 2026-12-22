"""Lower a score goal where players of the same rating really do worse than the constant says.

The models read a chart's constant and features. Some charts, mostly those with large
speed changes, are played far below that by everyone. Their real scores decide here:
the peers' median on this chart, plus how this player usually compares with the same
peers on charts of a similar constant. It only lowers goals. A player who already beats
that level keeps the chart with a small step, since the peers cannot speak for them.
"""
from bisect import bisect_left, bisect_right
from statistics import median

from taiko_bot.recommendation_pilot.actionability_r18 import target_action
from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary
from taiko_bot.recommendation_pilot.intelligence_r19 import number

VERSION = 'peer-difficulty/1'
WINDOW = .3             # charts of a similar constant
CHARTS = 8              # other songs needed inside the window
PLAYERS, ESS = 8, 5     # peers needed on each chart
HARDER = 30_000         # below this gap the constant is taken as right
# Scores set on delivered goals ended 28,000 (median) and 64,000 (upper quartile)
# above the usual level, 2026-12-04 to 12-22.
ROOM = {'stable': 30_000, 'pb_challenge': 60_000}
STEP = 10_000


def limits(rows, constants):
    """Per chart, for charts whose peers fall well short of their own similar charts."""
    points = []
    for row in rows:
        cohort = row.get('cohort') or {}
        constant = constants.get((row['song_id'], row['level']))
        players, ess, middle = (cohort.get(k) for k in ('playerCount', 'effectiveSampleSize', 'q50'))
        if (number(constant) and number(middle) and type(players) is int and players >= PLAYERS
                and number(ess) and ess >= ESS and cohort.get('grade') != 'unavailable'):
            points.append((constant, row['familyId'], middle, row['currentPB'], row['canonicalChartId'], players))
    points.sort(key=lambda p: (p[0], p[4]))
    order = [p[0] for p in points]
    result = {}
    for constant, family, middle, current, chart, players in points:
        near = [p for p in points[bisect_left(order, constant - WINDOW):bisect_right(order, constant + WINDOW)]
                if p[1] != family]
        if len(near) < CHARTS:
            continue
        gap = middle - median(p[2] for p in near)
        if gap > -HARDER:
            continue
        usual = middle + median(p[3] - p[2] for p in near)
        result[chart] = dict(version=VERSION, players=players, charts=len(near), gap=int(gap), usual=int(usual),
                             **{kind: int(max(usual + room, current + STEP)) // 100 * 100
                                for kind, room in ROOM.items()})
    return result


def apply(row, decision, predictions, limit, as_of):
    """Rebind lowered goals to the same evidence checks. Goals under the limit stay as they are."""
    if not limit:
        return decision
    decision['peerDifficulty'] = limit
    targets = decision['targets']
    for kind in ROOM:
        slot = targets[kind]
        before = slot['executableTarget']
        if before is None or before <= limit[kind]:
            continue
        target = limit[kind]
        action = target_action(dict(row, prediction=predictions['V1']), target, kind, as_of)
        if not action or action['actionability']['readiness'] not in ('ready_now', 'reasonable_stretch'):
            target = action = None
            slot['reasons'].append('peer_difficulty_target_not_supported')
        slot.update(executableTarget=target, chosenTarget=target, action=action,
                    b4=action['actionability'] if action else None, beforePeerDifficulty=before,
                    targetPosition=_position(row, target))
    stable, challenge = (targets[k]['executableTarget'] for k in ('stable', 'pb_challenge'))
    if stable is not None and challenge is not None and challenge <= stable:
        targets['pb_challenge'].update(executableTarget=None, chosenTarget=None, action=None, b4=None,
                                       targetPosition='unknown')
        targets['pb_challenge']['reasons'].append('no_distinct_challenge_above_stable_target')
    decision['cohort'] = cohort_summary(row.get('cohort') or {}, row['currentPB'],
        *(targets[k]['executableTarget'] for k in ('stable', 'pb_challenge')))
    return decision


def _position(row, target):
    return cohort_summary(row.get('cohort') or {}, row['currentPB'], stable=target)['positions']['stable']


def reachable(chart, threshold):
    """A badge line cannot be lowered, so only offer it inside the same limit."""
    limit = (chart.evidence.get('decision') or {}).get('peerDifficulty')
    return not limit or threshold <= limit['stable']
