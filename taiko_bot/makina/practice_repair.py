"""Reconcile a restored parent chain with facts already proved by its endpoints."""
import json

from . import endpoint_recovery, evidence, goal_rewards, practice_revision
from .continuous_evidence import achievement, after_start, attendance, gold_proof, growth_facts, met_before_delivery
from .release_calendar import ANCHOR


def _same_stage(prior, current):
    # A second live binding can prove the same physical endpoint. Compare
    # only for deduplication, never to authorize or settle a different goal.
    return (prior and prior.get('rawChart') == current.get('rawChart')
            and all(prior.get(k) == current.get(k)
                    for k in ('source', 'authority', 'player', 'sourceAccount', 'chart', 'topology'))
            and prior['record']['stage_cnt'] == current['record']['stage_cnt'])


def same_gap_play(raw, current):
    """A verified edge inside this exact interval reaches the same physical play."""
    old = json.loads(raw)
    return (old.get('evidence') == 'durable_source_endpoints'
            and old['previous_observation']['sequence'] < current['sequence']
            < old['current_observation']['sequence'] and _same_stage(old['current_observation'], current))


def witnessed(conn, player, previous, current):
    """A verified play inside a gap can preclude payment, never authorize it."""
    if not current.get('rawChart') or previous['sequence'] + 1 >= current['sequence']:
        return None
    for raw, in conn.execute(
            "SELECT detail FROM practice_event e WHERE player=? AND chart=? AND kind='play' "
            "AND json_extract(detail,'$.previous_observation.sequence')>=? AND " +
            practice_revision.current() + " ORDER BY id DESC",
            (player, current['chart'], previous['sequence'])):
        prior = json.loads(raw)['current_observation']
        if (previous['sequence'] < prior['sequence'] < current['sequence']
                and evidence.same_source_chart(prior, current)
                and prior['record']['stage_cnt'] == current['record']['stage_cnt']):
            return prior
    return None


def recorded(conn, player, chart, current, play, *, endpoints, historical, repair=False):
    if conn.execute("SELECT 1 FROM practice_event e WHERE player=? AND chart=? AND publication=? AND kind='play' AND " +
                    practice_revision.current(),
                    (player, chart, current['publication'])).fetchone():
        return current['publication']
    if historical:
        if repair and repair != current['publication']:
            # The endpoint can have a newer update clock than the actual
            # play. Match the stage *inside this exact gap*, never across
            # an unrelated counter reset, deletion or authorization.
            row = conn.execute("SELECT detail FROM practice_event e WHERE player=? AND chart=? "
                               "AND publication=? AND kind='play' AND " + practice_revision.current(),
                               (player, chart, repair)).fetchone()
            if row and same_gap_play(row[0], current):
                return repair
        # The actual play can precede a metadata-only endpoint receipt.
        # A lower counter in between is a separate, recoverable practice.
        sql = ("SELECT detail,publication FROM practice_event e WHERE player=? AND chart=? AND kind='play' AND "
               + practice_revision.current() + " ")
        if play['occurred_at'] is not None:
            rows = conn.execute(sql + 'AND occurred_at=?', (player, chart, play['occurred_at']))
        else:
            rows = conn.execute(sql + "AND occurred_at IS NULL AND interval_start<=? AND interval_end>=? "
                                "AND detail LIKE ?", (player, chart, play['interval_start'], play['interval_end'],
                                                      '%durable_source_endpoints%'))
        for raw, publication in rows:
            if _same_stage(json.loads(raw).get('current_observation'), current):
                return publication
    if endpoints:
        row = conn.execute("SELECT detail FROM practice_event e WHERE player=? AND chart=? AND kind='play' AND " +
                           practice_revision.current() + " ORDER BY id DESC LIMIT 1", (player, chart)).fetchone()
        if row:
            last = json.loads(row[0]).get('current_observation')
            if last and evidence._same_player(last, current):
                if last['record']['stage_cnt'] >= current['record']['stage_cnt']:
                    return last['publication']
    return None


def _milestone(item, kind):
    if kind == 'growth-crown':
        return evidence.crown_stage(item)
    field = 'high_score' if kind == 'growth-pb' else 'best_score_rank'
    return item['record'].get(field)


def _revised_after_play(old, current):
    """An exact play can predate a later edit to the same cumulative score."""
    end = old['current_observation']
    return (current['sequence'] < end['sequence'] and _same_stage(end, current)
            and evidence._complete_counters(current)
            and any(_milestone(current, kind) != _milestone(end, kind)
                    for kind in ('growth-pb', 'growth-flag', 'growth-crown')))


def _disproved_change(old, previous, current, kind):
    lower, end = old['previous_observation'], old['current_observation']
    if (old.get('evidence') != 'durable_source_endpoints'
            or not evidence._same_player(lower, previous) or not evidence._same_player(end, current)
            or not lower['sequence'] <= previous['sequence'] < current['sequence'] <= end['sequence']
            or (lower['record'].get('stage_cnt') or 0) > (previous['record'].get('stage_cnt') or 0)
            or end['record']['stage_cnt'] != current['record']['stage_cnt']):
        return False
    actual = _milestone(current, kind)
    if actual is None:
        return False
    # An edit can precede the play (already at the milestone) or follow
    # it (the final value still absent on the last actual play).
    return (previous['sequence'] > lower['sequence'] and _milestone(previous, kind) == actual
            or current['sequence'] < end['sequence'] and actual != _milestone(end, kind))


def growth(conn, player, existing, repair, spec, previous, current, start, play):
    if existing and not repair:
        return
    prior = {}
    if repair:
        # The broad receipt may not have proved *any* score change after
        # issuance, or only an interval. Do not hide a newly provable PB,
        # but never append a second copy of the same clock or milestone.
        # The play can stay at a later metadata-only endpoint while one
        # of its milestones has already been relocated to the true edge
        # by the other cursor. Prefer that proof over the broad receipt.
        prior = {kind: (number, json.loads(raw)) for number, kind, raw in conn.execute(
            "SELECT id,kind,detail FROM practice_event e WHERE player=? AND chart=? AND publication IN (?,?) "
            "AND kind IN ('growth-pb','growth-flag','growth-crown') AND " + practice_revision.current() +
            " ORDER BY CASE WHEN publication=? THEN 1 ELSE 0 END,id",
            (player, current['chart'], existing or repair, current['publication'], current['publication']))}
    if existing:
        for kind, (number, old) in prior.items():
            if _disproved_change(old, previous, current, kind):
                yield 'correction', dict(spec, category='correction', behavior_category='correction'), dict(
                    play, refines=number, corrected=kind, attribution='counter_correction',
                    reward_week=None, occurred_at=None, grade='B')
    for kind, actual, proof in growth_facts(spec, previous, current, start, play):
        if kind in prior:
            number, old = prior[kind]
            end = old['current_observation']
            # A broad clear -> perfect may resolve into two real plays.
            # Locate it by the highest stage. The earlier FC is a separate
            # transition, and the old aggregate must not survive as a third.
            if _milestone(current, kind) == _milestone(end, kind):
                old_start = old['previous_observation']
                new_baseline = (previous['sequence'] > old_start['sequence']
                                and _milestone(previous, kind) != _milestone(old_start, kind))
                first_proof = (old.get('evidence') == 'durable_source_endpoints'
                               and current['record']['stage_cnt'] < end['record']['stage_cnt'])
                if not (new_baseline or first_proof) and (old['occurred_at'] is not None or all(
                        old[k] == proof[k] for k in ('occurred_at', 'interval_start', 'interval_end'))):
                    continue
                if old.get('evidence') == 'durable_source_endpoints':
                    proof = dict(proof, refines=number)
        yield kind, actual, proof


def _upgrade(spec, since, now, previous, following, old):
    """Find the first true upgrade after the located pass, up to the existing one."""
    for current in following:
        if not evidence._child(previous, current) or not evidence._same_player(previous, current):
            break
        if old and current['sequence'] >= old['current_observation']['sequence']:
            break
        play = attendance(previous, current, since, now)
        if play and after_start(play, since) and goal_rewards.upgraded(spec, previous, current):
            proof = gold_proof(spec, previous, current, since, play)
            if proof:
                return proof, previous, current
        previous = evidence.advance(previous, current)
    # Re-attach the same verified transition to its now more precise
    # prerequisite. The original receipt still owns any payment.
    if old:
        start, end = old.pop('previous_observation'), old.pop('current_observation')
        return old, start, end


def _align_grade(conn, grant, now, target, previous, current, proof, following, event, old):
    number, spec = target['id'], target['spec']
    target['gold'] = proof.get('gold_clock') is not False and goal_rewards.gold(spec, previous, current)
    later = conn.execute("SELECT id,detail FROM practice_event e WHERE player=? AND target_id=? "
                         "AND kind='gold' AND " + practice_revision.current() + " ORDER BY id LIMIT 1",
                         (grant.player_id, number)).fetchone()
    if target['gold'] and later:
        # The pass itself already proved gold. Preserve the later
        # play and its old credit but retire its duplicate grade.
        event(conn, grant, None, 'correction', dict(spec, category='correction', behavior_category='correction'),
              dict(proof, refines=later[0], corrected='gold', attribution='earlier_gold',
                   reward_week=None, occurred_at=None, grade='B'), now, previous, current)
    elif not target['gold'] and (later or goal_rewards.confirmed(spec, old)):
        # A provisional gold may have stopped the usual watch. Include
        # verified samples after the missing segment, up to this grant.
        found = _upgrade(spec, target['started_at'], now, evidence.advance(previous, current),
                         following, json.loads(later[1]) if later else None)
        if found:
            upgrade, start, end = found
            if later:
                upgrade = dict(upgrade, refines=later[0])
            event(conn, grant, number, 'gold', spec, upgrade, now, start, end)
            target['gold'] = True
    # Locating a pass can change a week's distinct levels, the witness
    # for a first gold, or even remove a previously inferred grade.
    conn.execute('DELETE FROM makina_progress WHERE player=?', (grant.player_id,))


def _refute_pass(conn, grant, now, target, previous, current, event):
    """A missing receipt disproves the entire pass, including any later grade.

    Keep prior payments and original receipts. Corrections remove the goal
    and its upgrade from all derived counts, including future bonuses.
    """
    from .continuous_targets import invalidate_early
    number, spec = target['id'], target['spec']
    rows = conn.execute("SELECT id,kind FROM practice_event e WHERE player=? AND target_id=? "
                        "AND kind IN ('goal','gold') AND " + practice_revision.current(),
                        (grant.player_id, number)).fetchall()
    for receipt, kind in rows:
        proof = dict(previous=previous['publication'], publication=current['publication'],
                     refines=receipt, corrected=kind, refuted_target=number, attribution='met_before_delivery',
                     grade='B', occurred_at=None, interval_start=None, interval_end=None, reward_week=None)
        event(conn, grant, None, 'correction', dict(spec, category='correction', behavior_category='correction'),
              proof, now, previous, current)
    invalidate_early(conn, target)
    conn.execute('DELETE FROM makina_progress WHERE player=?', (grant.player_id,))


def locate_passes(conn, grant, now, gap, goals, previous, samples, event, *, series):
    """A standing/interval can be narrowed only by replaying the original target.

    Append a located proof without replacing the old receipt. Never move an
    already assigned pass between weeks. Subsequent gold still needs its own
    verified transition after this pass.
    """
    issued = {t['id']: t for t in goals if t['status'] == 'completed' and goal_rewards.counts(t['spec'])}
    if not issued:
        return
    rows = conn.execute("""SELECT id,target_id,detail,reward_week FROM practice_event e
        WHERE player=? AND chart=? AND publication=? AND kind='goal'
        AND NOT EXISTS (SELECT 1 FROM practice_event p WHERE p.player=e.player AND p.target_id=e.target_id
                        AND p.kind='goal' AND p.id>e.id)""",
                        (grant.player_id, gap['chart'], gap['end_publication'])).fetchall()
    for original, number, raw, assigned in rows:
        target, old = issued.get(number), json.loads(raw)
        if not target or old.get('evidence') != 'durable_source_endpoints':
            continue
        baseline, spec, since = json.loads(target['baseline']), target['spec'], target['started_at']
        prior = previous
        for index, current in enumerate(samples):
            observed = evidence.advance(prior, current)
            if prior['sequence'] >= baseline['sequence']:
                if met_before_delivery(spec, baseline, current, since):
                    _refute_pass(conn, grant, now, target, prior, current, event)
                    break
                play = attendance(prior, current, since, now)
                proof = achievement(spec, baseline, prior, current, since, play) if play else None
                # An earlier undated standing separates an ordinary pass
                # from a later, independently timed gold. It cannot move
                # a paid pass to an earlier week or date a single play.
                earlier = (assigned is None and old.get('attribution') == 'current_goal_standing'
                           and current['sequence'] < old['current_observation']['sequence'])
                # An edit just before or just after the last play can
                # establish the numerical standing, never the play's clock.
                edited = (not proof and not old.get('standing_only_by')
                          and spec['behavior_category'] in ('score_growth', 'crown')
                          and _same_stage(old['current_observation'], observed)
                          and endpoint_recovery.apart_from_play(spec, baseline, prior, observed))
                lower, upper = prior, current
                if not proof and (earlier or edited) and endpoint_recovery.comparable(target, prior, observed, play):
                    proof = endpoint_recovery.standing_proof(spec, baseline, observed, since, now, prior=prior)
                    lower, upper = baseline, observed
                if proof is not None:
                    week = proof['reward_week']
                    improved = old.get('occurred_at') is None or _revised_after_play(old, current)
                    if (((earlier or edited) and week is None) or (improved and week is not None
                                                                  and week >= ANCHOR and assigned in (None, week))):
                        located = event(conn, grant, number, 'goal', spec, dict(proof, refines=original),
                                        now, lower, upper, baseline)
                        if located:
                            following = (series[i][gap['chart']] for i in range(index + 1, len(series)))
                            _align_grade(conn, grant, now, target, lower, upper, proof, following, event, old)
                    break
            prior = observed
