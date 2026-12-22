"""Read-only projection of a frozen target, its verified facts and the independent week slot."""
import json
from collections import defaultdict

from . import evidence, goal_rewards
from .continuous_evidence import achievement, after_start, attendance, change_proof
from .continuous_targets import TERMINAL_REASONS


def attach_facts(conn, player, week, targets):
    """Batch-load observations and only facts on the charts selected for this page."""
    if not targets:
        return
    charts = {t['spec']['chart'] for t in targets}
    marks = ','.join('?' for _ in charts)
    args = (player, *charts)
    observations = {chart: json.loads(obs) for chart, obs in conn.execute(
        f'SELECT chart,observation FROM practice_observation WHERE player=? AND chart IN ({marks})', args)}
    slots = dict(conn.execute(f'SELECT chart,slot FROM weekly_reward_opportunity WHERE player=? AND week=? '
                              f'AND chart IN ({marks})', (player, week, *charts)))
    facts = defaultdict(list)
    # Use only dates supported by the evidence. A delayed claim cannot prove
    # a play happened after a newly delivered goal.
    for chart, kind, stamp, binding, source, raw in conn.execute(
            f"SELECT chart,kind,COALESCE(occurred_at,interval_start),"
            "json_extract(detail,'$.current_observation.binding'),"
            "json_extract(detail,'$.current_observation.source'),"
            "json_extract(detail,'$.current_observation.rawChart') FROM practice_event "
            f"WHERE player=? AND chart IN ({marks}) AND kind IN ('play','growth-pb','growth-flag','growth-crown') "
            "AND COALESCE(occurred_at,interval_start)>=?", (*args, min(t['started_at'] for t in targets))):
        facts[chart].append((kind, stamp, binding, source, raw))
    for target in targets:
        base, chart = target['baseline'], target['spec']['chart']
        if isinstance(base, str):
            base = json.loads(base)
        target['baseline'] = base
        target['observation'] = observations.get(chart) or base
        target['slot'] = slots.get(chart)
        target['facts'] = {kind for kind, stamp, binding, source, raw in facts[chart]
                           if base and stamp > target['started_at'] and binding == base['binding']
                           and source == base['source'] and raw == base.get('rawChart')}


def projection(row, *, full=False, publication=None, validity=None, grant=None):
    spec, current, baseline = row['spec'], row['observation'], row['baseline']
    module = (spec.get('predicate') or {}).get('module')
    reward = 'counted' if row.get('slot') is not None else 'full' if full else 'open'
    if grant and baseline and (baseline['player'], baseline['binding'], baseline['authority']) != (
            grant.player_id, grant.binding_observation, grant.source):
        return dict(state='unknown', current=None, met=None, score=None, start=None, reward=reward)
    facts = row.get('facts', set())
    state, value, met, score, start = 'unknown', None, None, None, None
    comparable = (current and baseline and evidence._same_player(current, baseline)
                  and (publication is None or current['publication'] == publication))
    if comparable and evidence._complete_counters(current):
        field = {'pb': 'high_score', 'flag': 'best_score_rank'}.get(module)
        if field:
            value = evidence.goal_measurement(spec, current, field)
        elif module == 'crown':
            value = evidence.crown_stage(current)
        if module in ('pb', 'flag', 'crown'):
            # The valid current score against the frozen goal. Whether history
            # proves when it was reached is a separate question, answered by `state`.
            met = evidence._met(spec, current)
        if field:
            score = evidence.goal_measurement(spec, current, 'high_score')
            if evidence._complete_counters(baseline):
                start = baseline['record']['high_score']
        uncertain = module in ('pb','flag','crown') and met is not False
        if not uncertain and not row.get('missing_chain'):
            state = 'played' if 'play' in facts else 'pending'
            improved_score = (module in ('pb', 'flag') and evidence._complete_counters(baseline)
                              and current['record']['high_score'] > baseline['record']['high_score'])
            if improved_score or (module and 'growth-'+module in facts):
                state = 'progressed'
            if state == 'pending' and 'play' not in facts and current['record']['stage_cnt'] != baseline['record'].get('stage_cnt'):
                state = 'unknown'
    elif comparable and evidence._training_without_record(spec, current):
        state = 'pending'
    if row['status'] == 'completed' or row.get('verified'):
        state = 'achieved'
    if validity or row['status'] in ('invalid', 'abandoned', 'replaced'):
        state = 'invalid' if not validity or validity in TERMINAL_REASONS else 'unknown'
    gold = False
    if comparable and goal_rewards.counts(spec):
        gold = goal_rewards.standing(spec, current) if spec.get('behavior_category', spec['category']) != 'specialist' else (
            state == 'achieved' and goal_rewards.gold(spec, baseline, current))
    return dict(state=state, current=value, met=met, score=score, start=start, reward=reward, gold=gold)


def advance_rows(grant, targets, now):
    """Preview unseen intervals using the same attendance and goal proofs as settlement."""
    if not targets:
        return
    groups = defaultdict(list)
    for row in targets:
        previous = row['observation']
        if previous and previous['publication'] != grant.publication_id:
            groups[(previous['sequence'], previous['publication'])].append(row)
    for (sequence, pub), rows in groups.items():
        charts = {r['spec']['chart'] for r in rows}
        if sequence + 1 == grant.sequence:
            series = (evidence.capture_many(grant, charts),)
        else:
            series = grant.evidence_series(sequence, pub, charts)
        if series is None:
            latest = evidence.capture_many(grant, charts)
            for row in rows:
                row.update(missing_chain=True, observation=latest[row['spec']['chart']])
            continue
        for sample in series:
            for row in rows:
                spec = row['spec']
                previous, current = row['observation'], sample[spec['chart']]
                start = row['started_at']
                play = attendance(previous, current, start, now)
                if play and after_start(play, start):
                    row['facts'].add('play')
                    if achievement(spec, row['baseline'], previous, current, start, play):
                        row['verified'] = True
                    if change_proof(previous, current, start, play):
                        for module, field in [('pb','high_score'), ('flag','best_score_rank')]:
                            before = previous['record'].get(field)
                            if type(before) is int and 0 < before < current['record'][field]:
                                row['facts'].add('growth-'+module)
                row['observation'] = evidence.advance(previous, current)
