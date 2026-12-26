"""Recover goals from their durable baselines; economic attribution stays separate."""
import json

from taiko_bot.portfolio.outcomes import source_interval_delta
from . import evidence, practice_repair
from .continuous_evidence import endpoint_attendance, met_before_delivery
from .continuous_targets import ACTIVE, close_preexisting


def recover(conn, grant, now, budget, by_chart, latest, consume, event, confirmed, interrupted):
    active = {chart: [t for t in targets if t['status'] in ACTIVE] for chart, targets in by_chart.items()}
    charts = {chart for chart, targets in active.items() if targets}
    missing = charts - latest.keys()
    if missing:
        latest.update(evidence.capture_many(grant, missing))
    for chart in sorted(charts):
        current = latest[chart]
        cursor = conn.execute('SELECT observation FROM practice_observation WHERE player=? AND chart=?',
                              (grant.player_id, chart)).fetchone()
        observed = json.loads(cursor[0]) if cursor else {}
        reset = observed.get('counterResetSequence', 0)
        if (observed.get('scoreConflict') and observed['publication'] == current['publication']
                and evidence._same_player(observed, current)):
            # Preserve the adjacent pair's disproof even when the first
            # baseline by itself makes the conflicting score look possible.
            latest[chart] = current = dict(current, scoreConflict=True)
        fresh = conn.execute(
            "SELECT 1 FROM practice_event WHERE player=? AND chart=? AND publication=? AND kind='play' "
            "AND json_extract(detail,'$.previous_observation.sequence')>=? "
            "AND json_extract(detail,'$.current_observation.binding')=?",
            (grant.player_id,chart,current['publication'],reset,grant.binding_observation)).fetchone() if reset else None
        targets = [target for target in active[chart]
                   if json.loads(target['baseline'])['sequence'] >= reset or fresh]
        seen = None
        if chart in interrupted:
            seen = practice_repair.witnessed(conn, grant.player_id, interrupted[chart][1], current)
            if seen:
                # Someone already saw this physical stage. Only the
                # issuer's own endpoints can prove the signed pass.
                targets = [t for t in targets if not close_preexisting(conn, t, seen)]
                if seen.get('lastPlayAt') != current.get('lastPlayAt'):
                    continue  # A clock-only correction cannot choose another week.
        anchors = {}
        for target in targets:
            baseline = json.loads(target['baseline'])
            # The signed goal keeps its original baseline, but a newer
            # observed standing can already disprove a later transition.
            earlier = interrupted.get(chart)
            if (earlier and baseline['sequence'] < earlier[1]['sequence']
                    and evidence._same_player(baseline, earlier[1])):
                # A later observation may constrain a receipt, never
                # grant eligibility that the original endpoints lacked.
                if not endpoint_attendance(baseline, current, target['started_at'], now):
                    continue
                baseline = earlier[1]
            anchors.setdefault((baseline['sequence'], baseline['publication'], target['started_at']), baseline)
        # A complete chain already considered each actual transition. An
        # older baseline must not join a correction with a later play and
        # use the latter's week for a numerical goal reached earlier.
        if chart in interrupted:
            for (_, _, start), previous in sorted(anchors.items()):
                consume(conn, grant, now, budget, chart, targets, start, previous, (current,), confirmed,
                        endpoints=True, witnessed=seen and seen['publication'])
        for target in targets:
            if target['status'] not in ACTIVE or close_preexisting(conn, target, current):
                continue
            baseline = json.loads(target['baseline'])
            if not standing(target['spec'], baseline, current, target['started_at'], now):
                continue
            # A valid current achievement is a completion fact. When its exact
            # time is unknown, it cannot select a reward week or spend a slot.
            proof = dict(grade='B', occurred_at=None, interval_start=None,
                         interval_end=int(evidence.source_time(current['syncedAt']).timestamp()),
                         reward_week=None, previous=baseline['publication'], publication=current['publication'],
                         attribution='current_goal_standing', evidence='durable_source_endpoints')
            event(conn, grant, target['id'], 'goal', target['spec'], proof, now, baseline, current, baseline)
            conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade='B' WHERE id=?",
                         (now, '已确认目标达标，达成周次不作推断', target['id']))
            target['status'] = 'completed'
            confirmed.add((chart, current['publication']))
        conn.executemany('DELETE FROM practice_pending_goal WHERE player=? AND target=?',
                         ((grant.player_id, t['id']) for t in targets if t['status'] == 'completed'))


def standing(spec, baseline, current, start, now):
    """Certify a numerical frozen goal, never a specialist weakness or play time."""
    if (spec['behavior_category'] not in ('score_growth', 'crown')
            or met_before_delivery(spec, baseline, current, start)
            or spec['behavior_category'] == 'score_growth' and not evidence.score_consistent(baseline, current, since=start)
            or not evidence._complete_counters(baseline) or not evidence._complete_counters(current)
            or not evidence._same_player(baseline, current)
            or baseline['sequence'] >= current['sequence'] or baseline['publication'] == current['publication']
            or evidence._met(spec, baseline) is not False or evidence._met(spec, current) is not True):
        return False
    before, after = (evidence.source_time(item['syncedAt']) for item in (baseline, current))
    if before is None or after is None or not before.timestamp() < after.timestamp() <= now or after.timestamp() < start:
        return False
    delta = source_interval_delta(baseline, current, current['player'])
    return delta is not None and delta > 0
