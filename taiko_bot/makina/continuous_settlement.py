"""Consume native intervals once, independently of targets' creation or reward week."""
from collections import defaultdict
import json

from . import candidates, evidence, free_practice, goal_rewards, practice_changes
from .settlement_inputs import observations_for, read_histories, restore_observation
from .continuous_evidence import achievement, after_start, attendance, endpoint_attendance, gold_proof, growth_facts
from .continuous_targets import settling, ACTIVE, TERMINAL_REASONS
from .ledger import activity, encode
from .reward_weeks import week_start
from .weekly_budget import Opportunities, award_weeks
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.runtime.request_timing import count, measured, phase


def _event(conn, grant, target, kind, spec, proof, now, previous, current, baseline=None):
    key = digest([spec['chart'], kind, target, proof['previous'], proof['publication']])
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


def _play_spec(goals, previous, current, play):
    first = free_practice.first(previous, current, play)
    training = next((g for g in goals if g['spec']['behavior_category'] == 'specialist' and after_start(play, g['started_at'])), None)
    selected = training or goals[0]
    behavior = 'discovery' if first else 'specialist' if training else 'replay'
    return dict(selected['spec'], category=behavior, behavior_category=behavior,
                kind='first' if first else 'basic' if training else 'play')


def _recover_goals(conn, grant, now, recovered, targets, histories):
    """Replay delayed delivery from its own baseline without rewinding chart attendance."""
    confirmed = set()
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
        for snapshot in series:
            current = snapshot[spec['chart']]
            play = attendance(previous, current, target['started_at'], now)
            proof = achievement(spec, json.loads(target['baseline']), previous, current, target['started_at'], play) if play else None
            if proof:
                fact = _event(conn, grant, target['id'], 'goal', spec, proof, now, previous, current,
                              json.loads(target['baseline']))
                if fact:
                    conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade=? WHERE id=?",
                                 (now, '已验证目标', proof['grade'], target['id']))
                    target.update(status='completed', gold=proof.get('gold_clock') is not False
                                  and goal_rewards.gold(spec, previous, current))
                    confirmed.add((spec['chart'], current['publication']))
                break
            previous = evidence.advance(previous, current)
    return confirmed


def _already_recorded(conn, player, chart, current, *, endpoints):
    if conn.execute("SELECT 1 FROM practice_event WHERE player=? AND chart=? AND publication=? AND kind='play'",
                    (player, chart, current['publication'])).fetchone():
        return True
    if not endpoints:
        return False
    # An open goal can observe the *same* endpoint in every later
    # publication. Never turn an unrelated sync into another play or PB.
    row = conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND kind='play' "
                       "ORDER BY id DESC LIMIT 1", (player, chart)).fetchone()
    if row:
        last = json.loads(row[0]).get('current_observation')
        if last and evidence._same_player(last, current):
            return last['record']['stage_cnt'] >= current['record']['stage_cnt']
    return False


def _consume(conn, grant, now, budget, chart, goals, started_at, previous, samples, confirmed, *, endpoints=False):
    for current in samples:
        verify = free_practice.attendance if not goals else endpoint_attendance if endpoints else attendance
        play = verify(previous, current, started_at, now)
        if play is not None and endpoints:
            play = dict(play, evidence='durable_source_endpoints')
        if play is not None:
            if goals:
                play_spec = _play_spec(goals, previous, current, play)
            else:
                play_spec = free_practice.spec(grant, previous, current, play)
            # Retain the attendance boundary even when the chart is later
            # re-enrolled under a different binding. A goal has its own clock.
            attendance_proof = dict(play, practice_start=started_at)
            # A repaired *adjacent* receipt may narrow an old endpoint
            # proof. Keep it with its own event key for chronological rechecking.
            existing_play = (endpoints or not goals) and _already_recorded(
                conn, grant.player_id, chart, current, endpoints=endpoints)
            play_event = None if existing_play else _event(conn, grant, None, 'play', play_spec, attendance_proof,
                                                           now, previous, current)
            behaviors = {play_spec['behavior_category']}
            if play_event is not None:
                confirmed.add((chart, current['publication']))
            for kind, spec, proof in (() if existing_play else growth_facts(play_spec, previous, current, started_at, play)):
                _event(conn, grant, None, kind, spec, dict(proof, practice_start=started_at), now, previous, current)
                if proof['reward_week'] == play['reward_week']:
                    behaviors.add(spec['behavior_category'])
            for target in goals:
                if target['status'] not in ACTIVE:
                    # A reached goal stays open for gold, whichever later week the play falls in.
                    if (target['status'] == 'completed' and not target.get('gold') and after_start(play, target['started_at'])
                            and goal_rewards.upgraded(target['spec'], previous, current)
                            and _later_than_pass(conn, grant.player_id, target['id'], previous)):
                        proof = gold_proof(target['spec'], previous, current, target['started_at'], play)
                        if proof is not None and evidence._same_player(json.loads(target['baseline']), current):
                            _event(conn, grant, target['id'], 'gold', target['spec'], proof, now, previous, current)
                            target['gold'] = True
                    continue
                proof = achievement(target['spec'], json.loads(target['baseline']), previous, current,
                                    target['started_at'], play)
                if proof is None:
                    continue
                fact = _event(conn, grant, target['id'], 'goal', target['spec'], proof, now,
                              previous, current, json.loads(target['baseline']))
                if fact is not None:
                    target.update(status='completed', gold=proof.get('gold_clock') is not False
                                  and goal_rewards.gold(target['spec'], previous, current))
                    conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade=? WHERE id=?",
                                 (now, '已验证目标', proof['grade'], target['id']))
                    confirmed.add((chart, current['publication']))
                    if proof['reward_week'] == play['reward_week']:
                        behaviors.add(target['spec']['behavior_category'])
            if play_event is not None:
                budget.spend(play_event, behaviors)
                activity(conn, grant.player_id, play['reward_week'] if play['reward_week'] is not None else week_start(now),
                         'PracticeVerified', now, '已核验真实练习，奖励以独立周账本为准',
                         encode(dict(event=play_event['id'], reward_week=play['reward_week'], spec=play_spec)))
        previous = evidence.advance(previous, current)
    return previous


def _later_than_pass(conn, player, target, previous):
    # A repaired gap can precede the ordinary pass. Gold must be a
    # subsequent transition of this exact goal, even on a delayed ACK.
    row = conn.execute("SELECT detail FROM practice_event "
                       "WHERE player=? AND target_id=? AND kind='goal' ORDER BY id LIMIT 1",
                       (player, target)).fetchone()
    if not row:
        return False
    initial = json.loads(row[0])['current_observation']
    return evidence._same_player(initial, previous) and initial['sequence'] <= previous['sequence']


@measured("makina.fact_reward_settlement")
def settle(conn, grant, now, rules, policy, *, recovered=(), restored=(), award_since=None, prepared=None, changes=None):
    anchored = (changes and changes.cursor and not changes.gap and now >= practice_changes.ANCHOR
                and changes.cursor == practice_changes.cursor(conn, grant))
    # The economic account is shared, but the receipt that issued a goal
    # belongs to one binding. Another authorized client can settle its own
    # practice without advancing that goal's last trusted observation.
    targets = [target for target in settling(conn, grant.player_id, independent=bool(anchored))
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
    observations = {}
    for observation in observations_for(conn, grant.player_id, by_chart):
        chart = observation['chart']
        if chart in by_chart:
            started_at, previous = observation['started_at'], json.loads(observation['observation'])
            if previous.get('binding') != grant.binding_observation:
                started_at, previous = restore_observation(conn, grant, chart, by_chart[chart])
            if previous['publication'] != grant.publication_id:
                observations[chart] = (started_at, previous)
                if previous['sequence'] + 1 < grant.sequence:
                    anchors[previous['sequence'], previous['publication']].add(chart)
    gaps = []
    for gap in conn.execute('SELECT * FROM practice_evidence_gap WHERE player=? ORDER BY end_sequence',
                            (grant.player_id,)):
        if gap['chart'] not in by_chart:
            continue
        previous = json.loads(gap['observation'])
        if previous.get('binding') != grant.binding_observation:
            continue
        anchors[previous['sequence'], previous['publication']].add(gap['chart'])
        gaps.append((gap, previous))
    ready_histories, latest = prepared or ({}, {})
    with phase('makina.historical_evidence'):
        histories = {anchor: ready_histories[anchor][1] for anchor, charts in anchors.items()
                     if anchor in ready_histories and charts <= ready_histories[anchor][0]}
        histories.update(read_histories(grant, {anchor: charts for anchor, charts in anchors.items()
                                                if anchor not in histories}))
    confirmed = _recover_goals(conn, grant, now, recovered, replay, histories)
    current_charts = {chart for chart, (_, prev) in observations.items()
                      if not histories.get((prev['sequence'], prev['publication']))
                      or chart not in histories[prev['sequence'], prev['publication']][-1]}
    with phase('makina.score_projection'):
        missing = current_charts - latest.keys()
        if missing:
            latest.update(evidence.capture_many(grant, missing))
    budget = Opportunities(conn, grant, now, rules, policy, restored)
    for gap, previous in gaps:
        chart = gap['chart']
        series = histories.get((previous['sequence'], previous['publication']))
        if series is None:
            continue
        samples = [snapshot[chart] for snapshot in series if snapshot[chart]['sequence'] <= gap['end_sequence']]
        if samples and samples[-1]['publication'] == gap['end_publication']:
            _consume(conn, grant, now, budget, chart, by_chart[chart], gap['started_at'], previous,
                     samples, confirmed)
            conn.execute('DELETE FROM practice_evidence_gap WHERE player=? AND chart=? AND end_publication=?',
                         (grant.player_id, chart, gap['end_publication']))
    interrupted = {}
    for chart, (started_at, previous) in observations.items():
        goals = by_chart[chart]
        if previous['sequence'] + 1 < grant.sequence:
            series = histories.get((previous['sequence'], previous['publication']))
            if series is None:
                interrupted[chart] = (started_at, previous['sequence'])
                conn.execute('INSERT INTO practice_evidence_gap VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                             (grant.player_id, chart, grant.publication_id, grant.sequence, started_at, encode(previous)))
                conn.execute('UPDATE practice_observation SET observation=? WHERE player=? AND chart=?',
                             (encode(evidence.advance(previous, latest[chart])), grant.player_id, chart))
                continue
            samples = [snapshot[chart] for snapshot in series]
        else:
            series = histories.get((previous['sequence'], previous['publication']))
            samples = [series[-1][chart] if series and chart in series[-1] else latest[chart]]
        previous = _consume(conn, grant, now, budget, chart, goals, started_at, previous, samples,
                            confirmed)
        conn.execute('UPDATE practice_observation SET observation=? WHERE player=? AND chart=?',
                     (encode(previous), grant.player_id, chart))
    def independent(chart, since, previous, current):
        # A partial receipt or a missing older page can interrupt the full
        # target history. Later adjacent, complete pairs still prove a
        # transition of the original signed goal. Never bridge the gap or
        # substitute the current chart's first sighting for its baseline.
        if chart in interrupted and not previous.get('incompleteHistory'):
            start, sequence = interrupted[chart]
            if sequence <= previous['sequence']:
                issued = [target for target in by_chart[chart]
                          if json.loads(target['baseline'])['sequence'] <= previous['sequence']]
                if issued:
                    _consume(conn, grant, now, budget, chart, issued, start, previous, (current,), confirmed)
        _consume(conn, grant, now, budget, chart, (), since, previous, (current,),
                 confirmed)

    practice_changes.settle(conn, grant, now, changes, independent)
    # Permanent target baselines remain usable after live receipt GC, cursor
    # reanchoring, delayed acknowledgements and upgrades from the old engine.
    from .endpoint_recovery import recover
    recover(conn, grant, now, budget, by_chart, latest, _consume, _event, confirmed)
    from .continuous_history import touched_weeks
    touched = touched_weeks(conn, grant.player_id, now)
    award_weeks(conn, grant, now, rules, changed=budget.changed, since=award_since, touched=touched)
    goal_rewards.award(conn, grant.player_id, now, touched=touched)
    from .goal_shortlist import refresh
    refresh(conn, grant.player_id, by_chart, latest, now=now, catalog=grant.catalog_revision)
    return dict(confirmed=len(confirmed), credited=budget.credited)
