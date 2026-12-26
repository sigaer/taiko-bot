"""Consume native intervals once, independently of targets' creation or reward week."""
from collections import defaultdict
from itertools import chain
import json

from . import candidates, evidence, free_practice, goal_rewards, practice_changes, practice_gaps, practice_repair
from .settlement_inputs import observations_for, read_histories, restore_observation, save_observations, stationary
from .continuous_evidence import achievement, after_start, attendance, endpoint_attendance, gold_proof
from .continuous_targets import close_preexisting, independent_since, settling, ACTIVE, TERMINAL_REASONS
from .ledger import activity, encode
from .reward_weeks import week_start
from .weekly_budget import Opportunities, award_weeks
from . import endpoint_recovery, practice_retraction, practice_revision
from taiko_bot.runtime.request_timing import count, measured, phase


def _event(conn, grant, target, kind, spec, proof, now, previous, current, baseline=None):
    key = practice_revision.key(spec['chart'], kind, target, proof)
    # Retain scoped source facts after the live cursor advances or archive objects
    # are collected. An auditor can recompute counters, causal bounds and the week.
    detail = dict(proof, previous_observation=previous, current_observation=current)
    if current['sequence'] > previous['sequence'] + 1 and proof.get('attribution') != 'current_goal_standing':
        detail['evidence'] = 'durable_source_endpoints'
    if baseline is not None:
        detail['goal_baseline'] = baseline
    cursor = conn.execute('INSERT INTO practice_event(player,chart,kind,target_id,event_key,publication,grade,'
        'occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
        'ON CONFLICT(player,event_key) DO NOTHING', (grant.player_id, spec['chart'], kind, target, key,
        proof['publication'], proof['grade'], proof['occurred_at'], proof['interval_start'], proof['interval_end'],
        proof['reward_week'], encode(spec), encode(detail), now))
    if cursor.rowcount:
        return dict(id=cursor.lastrowid, chart=spec['chart'], reward_week=proof['reward_week'])
    if kind == 'gold' and 'refines' not in proof:
        withdrawn = practice_revision.withdrawn_grade(conn, grant.player_id, target, key)
        if withdrawn:
            return _event(conn, grant, target, kind, spec, dict(proof, refines=withdrawn),
                          now, previous, current, baseline)


def _play_spec(goals, previous, current, play):
    first = free_practice.first(previous, current, play)
    training = next((g for g in goals if g['spec']['behavior_category'] == 'specialist'), None)
    selected = training or goals[0]
    behavior = 'discovery' if first else 'specialist' if training else 'replay'
    return dict(selected['spec'], category=behavior, behavior_category=behavior,
                kind='first' if first else 'basic' if training else 'play')


def _record_pass(conn, grant, now, target, previous, current, play, confirmed):
    """Apply the same transition to a live card and to its delayed delivery."""
    baseline, spec = json.loads(target['baseline']), target['spec']
    proof = achievement(spec, baseline, previous, current, target['started_at'], play)
    if not proof or not _event(conn, grant, target['id'], 'goal', spec, proof, now, previous, current, baseline):
        return None
    conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade=? WHERE id=?",
                 (now, '已验证目标', proof['grade'], target['id']))
    target.update(status='completed', completed_sequence=current['sequence'], gold=proof.get('gold_clock') is not False
                  and goal_rewards.gold(spec, previous, current))
    confirmed.add((spec['chart'], current['publication']))
    return proof


def _record_upgrade(conn, grant, now, target, previous, current, play):
    """Only a later, independent transition can upgrade the original pass."""
    if (target['status'] != 'completed' or target.get('gold')
            or not goal_rewards.upgraded(target['spec'], previous, current)
            or not _later_than_pass(conn, grant.player_id, target['id'], previous)):
        return
    proof = gold_proof(target['spec'], previous, current, target['started_at'], play)
    if proof is not None and evidence._same_player(json.loads(target['baseline']), current):
        _event(conn, grant, target['id'], 'gold', target['spec'], proof, now, previous, current)
        target.update(gold=True, completed_sequence=current['sequence'])


def _recover_goals(conn, grant, now, recovered, targets, histories, recovery, observations, cursors, gaps):
    """Replay delayed delivery from its own baseline without rewinding chart attendance."""
    confirmed = set()
    interrupted = {gap['chart'] for gap, _ in gaps}
    for target in targets:
        if target['id'] not in recovered:
            continue
        spec, previous = target['spec'], json.loads(target['baseline'])
        series = histories.get((previous['sequence'], previous['publication']))
        if series is None and previous['publication'] != grant.publication_id:
            continue
        conn.execute('DELETE FROM practice_pending_goal WHERE player=? AND target=?', (grant.player_id, target['id']))
        if not series:
            continue
        chart = spec['chart']
        if (not recovery and chart not in interrupted and observations.get(chart) == target['started_at']
                and previous == cursors[chart]):
            # The ordinary settlement below starts from this exact signed
            # observation and clock. One pass covers all such targets.
            continue
        if recovery:
            previous = recovery.constrain(previous)
        for snapshot in series:
            current = snapshot[spec['chart']]
            if close_preexisting(conn, target, current):
                break
            play = attendance(previous, current, target['started_at'], now)
            if play and _record_pass(conn, grant, now, target, previous, current, play, confirmed):
                break
            observed = evidence.advance(previous, current)
            if endpoint_recovery.intermediate(conn, grant, now, target, previous, observed, play, _event, confirmed):
                break
            previous = observed
    return confirmed


def _watching(target, sequence):
    """A delayed batch must retire a goal on exactly the same edge as a live visit."""
    if target['status'] in ACTIVE or target.get('completed_sequence', -1) >= sequence:
        return True
    spec = target['spec']
    return spec['behavior_category'] == 'specialist' or (goal_rewards.counts(spec) and not target.get('gold'))


def _consume(conn, grant, now, budget, chart, goals, started_at, previous, samples, confirmed, *,
             endpoints=False, repair=False, defer=None, witnessed=None, since=None):
    for current in samples:
        for target in goals:
            close_preexisting(conn, target, current)
        verify = free_practice.attendance if not goals else endpoint_attendance if endpoints else attendance
        play = verify(previous, current, started_at, now)
        # The per-chart observation can outlive the card that established
        # it. A future card must never label the player's own earlier play.
        # The independent cursor will verify that play against its own start.
        applicable = [g for g in goals if g['status'] != 'invalid' and play
                      and after_start(play, g['started_at'])
                      and (since is None or not after_start(play, since) or _watching(g, current['sequence']))]
        if goals and not applicable:
            play = None
        if play is not None and endpoints:
            play = dict(play, evidence='durable_source_endpoints')
        if play is not None:
            if goals:
                play_spec = _play_spec(applicable, previous, current, play)
            else:
                play_spec = free_practice.spec(grant, previous, current, play)
            # Retain the attendance boundary even when the chart is later
            # re-enrolled under a different binding. A goal has its own clock.
            attendance_proof = dict(play, practice_start=started_at)
            historical = current['sequence'] < grant.sequence
            existing_play = witnessed or ((endpoints or not goals or historical or repair) and practice_repair.recorded(
                conn, grant.player_id, chart, current, play, endpoints=endpoints, historical=historical, repair=repair))
            play_event = None if existing_play else _event(conn, grant, None, 'play', play_spec, attendance_proof,
                                                           now, previous, current)
            behaviors = {play_spec['behavior_category']}
            if play_event is not None:
                confirmed.add((chart, current['publication']))
            for kind, spec, proof in practice_repair.growth(
                    conn, grant.player_id, existing_play, repair, play_spec, previous, current, started_at, play):
                if kind == 'correction' and defer is not None:
                    # The true, earlier breakthrough may precede this card
                    # and be visible only on the independent cursor.
                    defer.append((spec, dict(proof, practice_start=started_at), previous, current))
                    continue
                fact = _event(conn, grant, None, kind, spec, dict(proof, practice_start=started_at), now, previous, current)
                if fact and (kind == 'correction' or (kind == 'growth-crown' and 'refines' in proof)):
                    # A disproved score or a narrower crown milestone (e.g.
                    # FC + perfect -> perfect alone) can reduce a distinct
                    # count. Only this player's derived index needs rebuilding.
                    conn.execute('DELETE FROM makina_progress WHERE player=?', (grant.player_id,))
                if kind != 'correction' and proof['reward_week'] == play['reward_week']:
                    behaviors.add(spec['behavior_category'])
            for target in applicable:
                if target['status'] not in ACTIVE:
                    _record_upgrade(conn, grant, now, target, previous, current, play)
                    continue
                proof = _record_pass(conn, grant, now, target, previous, current, play, confirmed)
                if (proof and proof['reward_week'] == play['reward_week']
                        and not goal_rewards.basic_exploration(target['spec'])):
                    behaviors.add(target['spec']['behavior_category'])
            if play_event is not None:
                budget.spend(play_event, behaviors)
                activity(conn, grant.player_id, play['reward_week'] if play['reward_week'] is not None else week_start(now),
                         'PracticeVerified', now, '已核验真实练习，奖励以独立周账本为准',
                         encode(dict(event=play_event['id'], reward_week=play['reward_week'], spec=play_spec)))
        observed = evidence.advance(previous, current)
        if not endpoints and current['sequence'] < grant.sequence:
            for target in goals:
                endpoint_recovery.intermediate(conn, grant, now, target, previous, observed, play, _event, confirmed)
        previous = observed
    return previous


def _later_than_pass(conn, player, target, previous):
    # A repaired gap can precede the ordinary pass. Gold must be a
    # subsequent transition of this exact goal, even on a delayed ACK.
    row = conn.execute("SELECT detail FROM practice_event e "
                       "WHERE player=? AND target_id=? AND kind='goal' AND " + practice_revision.current() +
                       " ORDER BY id DESC LIMIT 1",
                       (player, target)).fetchone()
    if not row:
        return False
    initial = json.loads(row[0])['current_observation']
    return evidence._same_player(initial, previous) and initial['sequence'] <= previous['sequence']


@measured("makina.fact_reward_settlement")
def settle(conn, grant, now, rules, policy, *, recovered=(), restored=(), award_since=None, prepared=None, changes=None):
    if changes and changes.cursor:
        raw = practice_changes.cursor(conn, grant)
        if raw != changes.cursor:
            changes = practice_changes.prepare(grant, raw, now)
    recovery = practice_changes.recovered_cautions(grant, changes)
    disputes = practice_retraction.disputes(conn, grant, chain(recovery.edges, recovery.following())) if recovery else {}
    disputed = {row['target_id'] for facts in disputes.values() for row, _, _ in facts if row['target_id'] is not None}
    since = independent_since(changes, now)
    # The economic account is shared, but the receipt that issued a goal
    # belongs to one binding. Another authorized client can settle its own
    # practice without advancing that goal's last trusted observation.
    targets = [target for target in settling(conn, grant.player_id, since=since, changes=changes, disputed=disputed)
               if json.loads(target['baseline']).get('binding') == grant.binding_observation]
    count('targets_checked', len(targets))
    count('distinct_charts', len({t['spec']['chart'] for t in targets}))
    with phase('makina.action_validity'):
        statuses = candidates.action_statuses(grant, (target['spec'].get('action') for target in targets))
    by_chart = defaultdict(list)
    anchors = defaultdict(set)
    replay = []
    for target in targets:
        reason = candidates.invalid_reason(target['spec'], grant, statuses)
        if reason:
            if reason in TERMINAL_REASONS and target['status'] in ACTIVE:
                conn.execute("UPDATE practice_target SET status='invalid',reason=? WHERE id=?", (reason, target['id']))
            continue
        chart = target['spec']['chart']
        by_chart[chart].append(target)
        if target['id'] in recovered and target['status'] in ACTIVE:
            baseline = json.loads(target['baseline'])
            replay.append(target)
            if baseline['publication'] != grant.publication_id:
                anchors[baseline['sequence'], baseline['publication']].add(chart)
    if recovered:
        conn.execute("DELETE FROM practice_pending_goal WHERE player=? AND target IN "
                     "(SELECT id FROM practice_target WHERE player=? AND status NOT IN ('offered','accepted'))",
                     (grant.player_id, grant.player_id))
    if disputes:
        practice_retraction.retract(conn, grant, now, by_chart, disputes, _event)
    observations = {}
    cursors = {}
    displaced = {}
    for observation in observations_for(conn, grant.player_id, by_chart):
        chart = observation['chart']
        if chart in by_chart:
            started_at, previous = observation['started_at'], json.loads(observation['observation'])
            if previous.get('binding') != grant.binding_observation:
                started_at, previous = restore_observation(conn, grant, chart, by_chart[chart])
            if held := previous.pop('disputedCursors', None):
                displaced[chart] = held
            cursors[chart] = previous
            if previous['publication'] != grant.publication_id:
                observations[chart] = started_at
                if previous['sequence'] + 1 < grant.sequence:
                    anchors[previous['sequence'], previous['publication']].add(chart)
    gaps = list(practice_gaps.pending(conn, grant, by_chart))
    for gap, previous in gaps:
        anchors[previous['sequence'], previous['publication']].add(gap['chart'])
    ready_histories, latest = prepared or ({}, {})
    with phase('makina.historical_evidence'):
        histories = {anchor: ready_histories[anchor][1] for anchor, charts in anchors.items()
                     if anchor in ready_histories and charts <= ready_histories[anchor][0]}
        histories.update(read_histories(grant, {anchor: charts for anchor, charts in anchors.items()
                                                if anchor not in histories}))
    confirmed = _recover_goals(conn, grant, now, recovered, replay, histories, recovery, observations, cursors, gaps)
    current_charts = {chart for chart in observations for prev in (cursors[chart],)
                      if not histories.get((prev['sequence'], prev['publication']))
                      or chart not in histories[prev['sequence'], prev['publication']][-1]}
    with phase('makina.score_projection'):
        missing = current_charts - latest.keys()
        if missing:
            latest.update(evidence.capture_many(grant, missing))
    budget = Opportunities(conn, grant, now, rules, policy, restored)
    corrections = []
    repaired = {}
    for gap, previous in gaps:
        chart = gap['chart']
        series = histories.get((previous['sequence'], previous['publication']))
        if series is None:
            continue
        samples = [snapshot[chart] for snapshot in series if snapshot[chart]['sequence'] <= gap['end_sequence']]
        if samples and samples[-1]['publication'] == gap['end_publication']:
            previous = practice_gaps.constrain(previous, repaired.get(chart))
            adverse = practice_retraction.disputes(conn, grant, practice_retraction.chain(previous, series))
            practice_retraction.retract(conn, grant, now, by_chart, adverse, _event)
            practice_repair.locate_passes(conn, grant, now, gap, by_chart[chart], previous, samples, _event,
                                          series=series)
            fixed = _consume(conn, grant, now, budget, chart, by_chart[chart], gap['started_at'], previous,
                             samples, confirmed, repair=gap['end_publication'], defer=corrections)
            if adverse and chart in cursors and cursors[chart]['sequence'] > fixed['sequence']:
                # Recheck the suffix under the recovered floor and any
                # earlier pass. The regular loop starts after this cursor.
                following = [step[chart] for step in series[len(samples):]
                             if step[chart]['sequence'] <= cursors[chart]['sequence']]
                _consume(conn, grant, now, budget, chart, by_chart[chart], gap['started_at'], fixed,
                         following, confirmed, since=since)
            repaired[chart] = (fixed, series)
            practice_gaps.resolved(conn, grant, gap)
    interrupted, preceding, unchanged = {}, {}, set()
    updates = {key: practice_gaps.constrain(cursors[key], item)
               for key, item in repaired.items() if key in cursors}
    if recovery:
        for key, current in cursors.items():
            constrained = recovery.constrain(updates.get(key, current))
            if constrained != current:
                updates[key] = constrained
    for chart, started_at in observations.items():
        previous = updates.get(chart, cursors[chart])
        goals = by_chart[chart]
        if previous['sequence'] + 1 < grant.sequence:
            series = histories.get((previous['sequence'], previous['publication']))
            if series is None:
                interrupted[chart] = (started_at, previous)
                preceding[chart] = previous
                practice_gaps.hold(conn, grant, chart, started_at, previous)
                updates[chart] = evidence.advance(previous, latest[chart])
                continue
            samples = [snapshot[chart] for snapshot in series]
        else:
            series = histories.get((previous['sequence'], previous['publication']))
            samples = [series[-1][chart] if series and chart in series[-1] else latest[chart]]
        idle = stationary(goals, previous, samples)
        if idle is not None:
            updates[chart] = idle
            unchanged.add(chart)
            continue
        preceding[chart] = samples[-2] if len(samples) > 1 else previous
        updates[chart] = _consume(conn, grant, now, budget, chart, goals, started_at, previous, samples,
                                  confirmed, since=since)
    # Do not copy another binding's adverse checkpoint into any receipt.
    save_observations(conn, grant.player_id,
                      {key: dict(item, disputedCursors=displaced[key]) if key in displaced else item
                       for key, item in updates.items()})
    cursors.update(updates)
    def independent(chart, since, previous, current, *, repair):
        # A partial receipt or a missing older page can interrupt the full
        # target history. Later adjacent, complete pairs still prove a
        # transition of the original signed goal. Never bridge the gap or
        # substitute the current chart's first sighting for its baseline.
        if not repair and chart in interrupted and not previous.get('incompleteHistory'):
            start, lower = interrupted[chart]
            if lower['sequence'] <= previous['sequence']:
                issued = [target for target in by_chart[chart]
                          if json.loads(target['baseline'])['sequence'] <= previous['sequence']]
                if issued:
                    _consume(conn, grant, now, budget, chart, issued, start, previous, (current,), confirmed)
        _consume(conn, grant, now, budget, chart, (), since, previous, (current,),
                 confirmed, repair=repair)

    retry = practice_changes.settle(conn, grant, now, changes, independent)
    for spec, proof, previous, current in corrections:
        # A confirmed play already used this exact revision key. Only
        # retire a change for which neither cursor found a real transition.
        if _event(conn, grant, None, 'correction', spec, proof, now, previous, current):
            conn.execute('DELETE FROM makina_progress WHERE player=?', (grant.player_id,))
    # Permanent target baselines remain usable after live receipt GC, cursor
    # reanchoring, delayed acknowledgements and upgrades from the old engine.
    endpoint_recovery.recover(conn, grant, now, budget, by_chart, latest, _consume, _event, confirmed,
                              interrupted, cursors, preceding=preceding, unchanged=unchanged)
    from .continuous_history import touched_weeks
    touched = touched_weeks(conn, grant.player_id, now)
    award_weeks(conn, grant, now, rules, changed=budget.changed, since=award_since, touched=touched)
    goal_rewards.award(conn, grant.player_id, now, touched=touched)
    from .goal_shortlist import refresh
    refresh(conn, grant.player_id, by_chart, cursors, now=now, catalog=grant.catalog_revision, grant=grant)
    return dict(confirmed=len(confirmed), credited=budget.credited, retry=retry)
