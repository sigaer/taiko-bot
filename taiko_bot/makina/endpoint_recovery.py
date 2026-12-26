"""Recover goals from their durable baselines; economic attribution stays separate."""
import json

from taiko_bot.portfolio.outcomes import source_interval_delta
from . import evidence, goal_rewards, practice_revision
from .continuous_evidence import endpoint_attendance, met_before_delivery
from .continuous_targets import ACTIVE, close_preexisting


def _improved(target, previous, current):
    """After an epoch reset, another play of a restored score cannot certify a goal."""
    if not previous or not evidence._same_player(previous, current):
        return False
    predicate = target['spec'].get('predicate') or {}
    if predicate.get('module') == 'crown':
        before, after = map(evidence.crown_stage, (previous, current))
    else:
        field = 'best_score_rank' if predicate.get('module') == 'flag' else 'high_score'
        before, after = (item['record'].get(field) for item in (previous, current))
    return before is not None and after is not None and after > before


def apart_from_play(spec, baseline, prior, current):
    if (not prior or not baseline['sequence'] < prior['sequence'] < current['sequence']
            or not evidence._same_player(prior, current) or not evidence._complete_counters(prior)):
        return False
    if prior['record']['stage_cnt'] == current['record']['stage_cnt']:
        # A change to the goal without a new play is a correction. An
        # unchanged later publication alone is not evidence of an edit.
        return (evidence._met(spec, prior) is False
                or goal_rewards.standing(spec, prior) != goal_rewards.standing(spec, current))
    return evidence._met(spec, prior) is True


def standing_proof(spec, baseline, current, start, now, *, prior=None):
    if not standing(spec, baseline, current, start, now):
        return None
    proof = dict(grade='B', occurred_at=None, interval_start=None,
                 interval_end=int(evidence.source_time(current['syncedAt']).timestamp()),
                 reward_week=None, previous=baseline['publication'], publication=current['publication'],
                 attribution='current_goal_standing', evidence='durable_source_endpoints')
    if apart_from_play(spec, baseline, prior, current):
        proof['standing_only_by'] = prior['publication']
    return proof


def record_standing(conn, grant, now, target, current, event, confirmed, *, prior=None):
    """Keep the earliest verified numerical standing. It never selects a reward week."""
    spec, baseline = target['spec'], json.loads(target['baseline'])
    proof = standing_proof(spec, baseline, current, target['started_at'], now, prior=prior)
    if not proof:
        return False
    if not event(conn, grant, target['id'], 'goal', spec, proof, now, baseline, current, baseline):
        return False
    conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade='B' WHERE id=?",
                 (now, '已确认目标达标，达成周次不作推断', target['id']))
    target.update(status='completed', gold=goal_rewards.gold(spec, baseline, current),
                  completed_sequence=current['sequence'])
    confirmed.add((spec['chart'], current['publication']))
    return True


def comparable(target, previous, observed, play):
    if (target['spec']['behavior_category'] not in ('crown', 'score_growth')
            or observed.get('scoreConflict') and target['spec']['behavior_category'] == 'score_growth'
            or any((observed['record'].get(k) or 0) < v for k, v in observed.get('counterFloor', {}).items())):
        return False
    reset = observed.get('counterResetSequence')
    if reset and json.loads(target['baseline'])['sequence'] < reset:
        if not play or previous['sequence'] < reset or not _improved(target, previous, observed):
            return False
    return True


def intermediate(conn, grant, now, target, previous, observed, play, event, confirmed):
    """Replay the same standing check a visit at this intermediate publication would have run."""
    if (target['status'] not in ACTIVE or observed['sequence'] >= grant.sequence
            or not comparable(target, previous, observed, play)):
        return False
    return record_standing(conn, grant, now, target, observed, event, confirmed, prior=previous)


def recover(conn, grant, now, budget, by_chart, latest, consume, event, confirmed, interrupted, cursors, *, preceding,
            unchanged=()):
    from .practice_repair import witnessed
    active = {chart: [t for t in targets if t['status'] in ACTIVE] for chart, targets in by_chart.items()
              if chart not in unchanged}
    charts = {chart for chart, targets in active.items() if targets}
    missing = charts - latest.keys()
    if missing:
        latest.update(evidence.capture_many(grant, missing))
    for chart in sorted(charts):
        current = latest[chart]
        observed = cursors.get(chart, {})
        reset = observed.get('counterResetSequence', 0)
        if (observed.get('scoreConflict') and observed['publication'] == current['publication']
                and evidence._same_player(observed, current)):
            # Preserve the adjacent pair's disproof even when the first
            # baseline by itself makes the conflicting score look possible.
            latest[chart] = current = dict(current, scoreConflict=True)
        if any((observed['record'].get(k) or 0) < v for k, v in observed.get('counterFloor', {}).items()):
            # The last pair is still below a recovered high water. A goal
            # signed in the gap cannot overrule that adverse observation.
            continue
        fresh = conn.execute(
            "SELECT detail FROM practice_event e WHERE player=? AND chart=? AND publication=? AND kind='play' "
            "AND json_extract(detail,'$.previous_observation.sequence')>=? "
            "AND json_extract(detail,'$.current_observation.binding')=? AND " + practice_revision.current(),
            (grant.player_id,chart,current['publication'],reset,grant.binding_observation)).fetchone() if reset else None
        prior = json.loads(fresh[0])['previous_observation'] if fresh else None
        targets = [target for target in active[chart]
                   if not reset or json.loads(target['baseline'])['sequence'] >= reset
                   or _improved(target, prior, current)]
        seen = None
        if chart in interrupted:
            seen = witnessed(conn, grant.player_id, interrupted[chart][1], current)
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
            record_standing(conn, grant, now, target, current, event, confirmed, prior=preceding.get(chart))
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
