"""Read-only projection of a frozen target, its verified facts and the independent week slot."""
import json
from collections import defaultdict

from . import evidence, goal_rewards, practice_revision
from .continuous_evidence import achievement, after_start, attendance, change_proof
from .continuous_targets import TERMINAL_REASONS
from .shared_experience_evidence import delivered
from .shared_experience_query import RECEIPT_JOIN


RECEIPT_FIELDS = "x.action AS sent_action,x.at AS sent_at,d.reason AS sync_reason,d.at AS sync_at"


def exposures(conn, player, delivery):
    """Resolve this sheet to each immutable target and its issuing receipt."""
    return conn.execute(f'SELECT t.*,e.action AS exposed,{RECEIPT_FIELDS} FROM practice_target_exposure e '
                        'JOIN practice_target t ON t.id=e.target ' + RECEIPT_JOIN +
                        'WHERE e.delivery=? AND t.player=? ORDER BY t.id', (delivery, player))


def read_baseline(value):
    """A partial historical row cannot borrow the current chart cursor as its start."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _same_grant(baseline, grant):
    return grant and (baseline.get('player'), baseline.get('binding'), baseline.get('authority')) == (
        grant.player_id, grant.binding_observation, grant.source)


def can_follow(row, spec, baseline, grant, now):
    """A later exposure of the same key never transfers the original claim."""
    if (not baseline or not _same_grant(baseline, grant) or type(row['started_at']) is not int
            or not 0 < row['started_at'] <= now):
        return False
    try:
        if goal_rewards.counts(spec):
            return delivered(row, spec, baseline, now)
        return not evidence.accept_reason(spec, baseline)
    except (KeyError, TypeError, ValueError):
        return False


def _practice_kinds(conn, player, scopes):
    """At most four answers per start, even for years of practice on one chart."""
    postgres = getattr(conn, 'postgres', False)
    same = 'IS NOT DISTINCT FROM' if postgres else 'IS'
    # SQLite lacks column histograms in the offline build. A time-only
    # scan there can revisit every play for a badge the chart never got.
    index = '' if postgres else ' INDEXED BY practice_event_chart_order'
    # A play strictly after issue must also be observed strictly later.
    # The source clock, immutable identity and corrections still decide
    # every match: delayed observation alone cannot move a play.
    kinds = ('play', 'growth-pb', 'growth-flag', 'growth-crown')
    probes = ','.join(f"""(
        SELECT 1 FROM practice_event e{index} WHERE e.player=? AND e.chart=s.chart AND e.kind='{kind}'
        AND e.observed_at>s.issued AND {practice_revision.current()}
        AND COALESCE(e.occurred_at,e.interval_start)>s.issued
        AND json_extract(detail,'$.current_observation.binding')=s.binding
        AND json_extract(detail,'$.current_observation.source')=s.source
        AND json_extract(detail,'$.current_observation.rawChart') {same} s.raw
        LIMIT 1)""" for kind in kinds)
    # One query for the whole page. Give each target its own chart and
    # date constants. Otherwise a very old target on the same sheet can
    # force a scan of the entire history for a newly issued one.
    keys = list(scopes)
    for offset in range(0, len(keys), 32):
        batch = keys[offset:offset + 32]
        query = 'WITH starts AS (SELECT MAX(observed_at) AS latest FROM practice_event WHERE player=?) '
        query += ' UNION ALL '.join(f"""SELECT {i},{probes}
            FROM (SELECT ? AS chart,CAST(? AS BIGINT) AS issued,? AS binding,? AS source,? AS raw) s
            WHERE s.issued<(SELECT latest FROM starts)""" for i in range(len(batch)))
        args = [field for key in batch for field in ((player,) * len(kinds) + key)]
        for position, *found in conn.execute(query, (player, *args)):
            for target in scopes[batch[position]]:
                target['facts'].update(kind for kind, match in zip(kinds, found) if match)


def attach_facts(conn, player, week, targets, *, grant=None, now=None):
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
    scopes = defaultdict(list)
    for target in targets:
        base, chart = read_baseline(target['baseline']), target['spec']['chart']
        target['baseline'] = base
        target['observation'] = observations.get(chart) or base
        target['slot'] = slots.get(chart)
        target['facts'] = set()
        if now is not None and not can_follow(target, target['spec'], base, grant, now):
            target['display_only'] = True
            continue
        start = target['started_at']
        if base and type(start) is int and base.get('binding') and base.get('source'):
            scopes[chart, start, base['binding'], base['source'], base.get('rawChart')].append(target)
    _practice_kinds(conn, player, scopes)


def projection(row, *, full=False, publication=None, validity=None, grant=None):
    spec, current, baseline = row['spec'], row['observation'], row['baseline']
    module = (spec.get('predicate') or {}).get('module')
    reward = 'counted' if row.get('slot') is not None else 'full' if full else 'open'
    if row.get('display_only') or not baseline or (grant and not _same_grant(baseline, grant)):
        return dict(state='unknown', current=None, met=None, score=None, start=None, reward=reward, display_only=True)
    facts = row.get('facts', set())
    state, value, met, score, start = 'unknown', None, None, None, None
    comparable = (current and baseline and evidence._same_player(current, baseline)
                  and (publication is None or current['publication'] == publication))
    measurable = (comparable and evidence._complete_counters(current)
                  and (module not in ('pb', 'flag') or evidence.score_consistent(
                      baseline, current, since=row.get('started_at'))))
    training = comparable and not measurable and evidence._training_without_record(spec, current)
    if measurable:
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
    elif training:
        state = 'pending'
    if row['status'] == 'completed' or row.get('verified'):
        state = 'achieved'
    if validity or row['status'] in ('invalid', 'abandoned', 'replaced'):
        state = 'invalid' if not validity or validity in TERMINAL_REASONS else 'unknown'
    gold = False
    if (measurable and goal_rewards.counts(spec)
            and (module == 'crown' and current['record']['dondaful_combo_cnt']
                 or evidence.score_consistent(baseline, current, since=row.get('started_at')))):
        gold = goal_rewards.standing(spec, current) if spec.get('behavior_category', spec['category']) != 'specialist' else (
            state == 'achieved' and goal_rewards.gold(spec, baseline, current))
    result = dict(state=state, current=value, met=met, score=score, start=start, reward=reward, gold=gold)
    if validity or state == 'invalid' or not (measurable or training):
        result['display_only'] = True
    return result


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
                    if (evidence.score_consistent(previous, current, since=start)
                            and change_proof(previous, current, start, play)):
                        for module, field in [('pb','high_score'), ('flag','best_score_rank')]:
                            before = previous['record'].get(field)
                            if type(before) is int and 0 < before < current['record'][field]:
                                row['facts'].add('growth-'+module)
                row['observation'] = evidence.advance(previous, current)
