"""Consume native intervals once, independently of targets' creation or reward week."""
from collections import defaultdict
import json

from . import candidates, evidence
from .continuous_evidence import achievement, after_start, attendance, growth_facts
from .continuous_targets import rows, ACTIVE
from .ledger import activity, encode
from .reward_weeks import week_start
from .weekly_budget import ensure_week, spend, award_weeks
from taiko_bot.portfolio.acceptance import digest


def _event(conn, grant, target, kind, spec, proof, now, previous, current, baseline=None):
    key = digest([spec['chart'], kind, target, proof['previous'], proof['publication']])
    # Retain scoped source facts after the live cursor advances or archive objects
    # are collected. An auditor can recompute counters, causal bounds and the week.
    detail = dict(proof, previous_observation=previous, current_observation=current)
    if baseline is not None:
        detail['goal_baseline'] = baseline
    cursor = conn.execute('INSERT INTO practice_event(player,chart,kind,target_id,event_key,publication,grade,'
        'occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
        'ON CONFLICT(player,event_key) DO NOTHING', (grant.player_id, spec['chart'], kind, target, key,
        proof['publication'], proof['grade'], proof['occurred_at'], proof['interval_start'], proof['interval_end'],
        proof['reward_week'], encode(spec), encode(detail), now))
    return conn.execute('SELECT * FROM practice_event WHERE id=?', (cursor.lastrowid,)).fetchone() if cursor.rowcount else None


def _play_spec(goals, previous, current, play):
    first = evidence.known_unplayed(previous) and current['record']['stage_cnt'] == 1
    training = next((g for g in goals if g['spec']['behavior_category'] == 'specialist' and after_start(play, g['started_at'])), None)
    selected = training or goals[0]
    behavior = 'discovery' if first else 'specialist' if training else 'replay'
    return dict(selected['spec'], category=behavior, behavior_category=behavior,
                kind='first' if first else 'basic' if training else 'play')


def _recover_goals(conn, grant, now, recovered):
    """Replay a delayed delivered goal from its own baseline, never rewind chart attendance."""
    confirmed = set()
    for target in rows(conn, grant.player_id):
        if target['id'] not in recovered or target['status'] not in ACTIVE:
            continue
        spec, previous = target['spec'], json.loads(target['baseline'])
        if candidates.invalid_reason(spec, grant) is not None or previous['publication'] == grant.publication_id:
            continue
        series = grant.evidence_series(previous['sequence'], previous['publication'], {spec['chart']})
        if series is None:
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
                    confirmed.add((spec['chart'], current['publication']))
                break
            previous = evidence.advance(previous, current)
    return confirmed


def settle(conn, grant, now, rules, policy, *, recovered=()):
    confirmed = _recover_goals(conn, grant, now, recovered)
    by_chart = defaultdict(list)
    for target in rows(conn, grant.player_id):
        if (target['status'] in (*ACTIVE, 'completed') and target['baseline'] is not None
                and candidates.invalid_reason(target['spec'], grant) is None):
            by_chart[target['spec']['chart']].append(target)
    credited = set()
    for chart, goals in by_chart.items():
        observation = conn.execute('SELECT * FROM practice_observation WHERE player=? AND chart=?',
                                   (grant.player_id, chart)).fetchone()
        if observation is None:
            continue
        previous = json.loads(observation['observation'])
        if previous['publication'] == grant.publication_id:
            continue
        if previous['sequence'] + 1 < grant.sequence:
            series = grant.evidence_series(previous['sequence'], previous['publication'], {chart})
            if series is None:
                current = evidence.capture(goals[0]['spec'], grant)
                conn.execute('UPDATE practice_observation SET observation=? WHERE player=? AND chart=?',
                             (encode(evidence.advance(previous, current)), grant.player_id, chart))
                continue  # a missing chain cannot manufacture a play or reward
            samples = [snapshot[chart] for snapshot in series]
        else:
            samples = [evidence.capture(goals[0]['spec'], grant)]
        for current in samples:
            play = attendance(previous, current, observation['started_at'], now)
            if play is not None:
                play_spec = _play_spec(goals, previous, current, play)
                play_event = _event(conn, grant, None, 'play', play_spec, play, now, previous, current)
                behaviors = {play_spec['behavior_category']}
                if play_event is not None:
                    confirmed.add((chart, current['publication']))
                    if play['reward_week'] is not None:
                        ensure_week(conn, grant, play['reward_week'], now, rules, policy)
                    activity(conn, grant.player_id, play['reward_week'] if play['reward_week'] is not None else week_start(now),
                             'PracticeVerified', now, '已核验真实练习，奖励以独立周账本为准',
                             encode(dict(event=play_event['id'], reward_week=play['reward_week'], spec=play_spec)))
                for kind, spec, proof in growth_facts(play_spec, previous, current, observation['started_at'], play):
                    _event(conn, grant, None, kind, spec, proof, now, previous, current)
                    if proof['reward_week'] == play['reward_week']:
                        behaviors.add(spec['behavior_category'])
                for target in goals:
                    if target['status'] not in ACTIVE:
                        continue
                    proof = achievement(target['spec'], json.loads(target['baseline']), previous, current,
                                        target['started_at'], play)
                    if proof is None:
                        continue
                    fact = _event(conn, grant, target['id'], 'goal', target['spec'], proof, now,
                                  previous, current, json.loads(target['baseline']))
                    if fact is not None:
                        target['status'] = 'completed'
                        conn.execute("UPDATE practice_target SET status='completed',completed_at=?,reason=?,grade=? WHERE id=?",
                                     (now, '已验证目标', proof['grade'], target['id']))
                        confirmed.add((chart, current['publication']))
                        if proof['reward_week'] == play['reward_week']:
                            behaviors.add(target['spec']['behavior_category'])
                if play_event is not None:
                    result = spend(conn, grant, play_event, now, rules, policy, behaviors)
                    if result and result['credited']:
                        credited.add(chart)
            previous = evidence.advance(previous, current)
        conn.execute('UPDATE practice_observation SET observation=? WHERE player=? AND chart=?',
                     (encode(previous), grant.player_id, chart))
    award_weeks(conn, grant, now, rules)
    return dict(confirmed=len(confirmed), credited=credited)
