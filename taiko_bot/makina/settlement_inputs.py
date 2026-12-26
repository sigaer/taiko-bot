"""Prepare scoped evidence from immutable native publications before reserving the writer."""
from collections import defaultdict
import json

from taiko_bot.runtime.request_timing import measured
from . import evidence, practice_gaps, practice_revision


def stationary(goals, previous, samples):
    """Advance clocks and adverse evidence when every possible play delta is zero.

    Compare against *each* frozen baseline, not just the latest observation.
    If any card saw an earlier count, its undated numerical standing still
    needs the regular verification path. Never infer zero for a missing row.
    """
    count = previous['record'].get('stage_cnt')
    if type(count) is not int or previous['state'] != 'present':
        return None
    if any(item['state'] != 'present' or item['record'].get('stage_cnt') != count for item in samples):
        return None
    for target in goals:
        baseline = json.loads(target['baseline'])
        if baseline['state'] != 'present' or baseline['record'].get('stage_cnt') != count:
            return None
    for item in samples:
        previous = evidence.advance(previous, item)
    return previous



def read_histories(grant, anchors):
    if not anchors:
        return {}
    # Several targets may start at different points in the same chain. A
    # verified chain proves any suffix whose exact anchor pointer matches.
    ordered = sorted(anchors)
    eligible = [a for a in ordered if 0 < grant.sequence - a[0]]
    results = dict.fromkeys(ordered)
    while eligible:
        start = eligible.pop(0)
        charts = set().union(anchors[start], *(anchors[a] for a in eligible))
        series = grant.evidence_series(*start, charts)
        results[start] = series
        if not series:
            continue
        for anchor in tuple(eligible):
            suffix = series[anchor[0] - start[0]:]
            if suffix and next(iter(suffix[0].values()))['parent'] == anchor[1]:
                results[anchor] = suffix
                eligible.remove(anchor)
    return results


def observations_for(conn, player, charts):
    names = list(charts)
    for offset in range(0, len(names), 300):
        part = names[offset:offset+300]
        yield from conn.execute('SELECT chart,started_at,observation FROM practice_observation WHERE player=? '
                                'AND chart IN (' + ','.join('?' for _ in part) + ')', (player, *part))


def save_observations(conn, player, updates):
    """Install the final cursor for each chart once, within the existing writer."""
    from .ledger import encode
    names = list(updates)
    for offset in range(0, len(names), 200):
        part = names[offset:offset+200]
        values = ','.join('(?,?)' for _ in part)
        args = [v for chart in part for v in (chart, encode(updates[chart]))]
        conn.execute(f'WITH moved(name,body) AS (VALUES {values}) '
                     'UPDATE practice_observation AS o SET observation=moved.body FROM moved '
                     'WHERE o.player=? AND o.chart=moved.name', (*args, player))


def restore_observation(conn, grant, chart, goals):
    """Reopen a displaced goal cursor from the original binding's evidence.

    Two QQ bindings can have different live goals on one chart. The
    single physical read cursor may belong to either one. Resume only
    from a frozen baseline or an already certified fact of this binding.
    """
    from .continuous_targets import _chart
    first = min(goals, key=lambda goal: (goal['started_at'], goal['id']))
    baseline = previous = json.loads(first['baseline'])
    fact = conn.execute(
        "SELECT detail FROM practice_event e WHERE player=? AND chart=? AND kind IN ('play','goal','gold') "
        "AND json_extract(detail,'$.current_observation.binding')=? AND " + practice_revision.current() +
        " ORDER BY id DESC LIMIT 1",
        (grant.player_id, chart, grant.binding_observation)).fetchone()
    if fact:
        detail = json.loads(fact[0])
        current = detail['current_observation']
        if (evidence._identified(current) and evidence._same_player(baseline, current)
                and baseline['sequence'] < current['sequence'] <= grant.sequence):
            previous = evidence.advance(detail['previous_observation'], current)
    previous = _chart(conn, grant.player_id, chart, first['started_at'], baseline, previous,
                      through=grant.sequence)
    return first['started_at'], previous


def select_inputs(conn, grant):
    """Cache only observations, scoped to this native grant and these anchors.

    The writer repeats target and observation selection, so a concurrent receipt
    or newly advanced cursor can never be consumed against stale prepared state.
    """
    anchors = defaultdict(set)
    adjacent = set()
    def select(chart, previous, include_adjacent):
        if previous['publication'] == grant.publication_id or previous.get('binding') != grant.binding_observation:
            return
        if include_adjacent or previous['sequence'] + 1 < grant.sequence:
            anchors[previous['sequence'], previous['publication']].add(chart)
        else:
            adjacent.add(chart)

    # The writer checks all live targets again. Do not prepare expensive
    # histories for inactive charts, or depend on retired observation rows.
    from . import continuous_targets, practice_changes
    watch = continuous_targets._watch(conn, grant.player_id, practice_changes.cursor(conn, grant) is not None)
    charts = {chart for chart, in continuous_targets.live_rows(
        conn, grant.player_id, watch, "json_extract(t.spec,'$.chart')")}
    for chart, _, raw in observations_for(conn, grant.player_id, charts):
        select(chart, json.loads(raw), False)
    for (raw,) in conn.execute('SELECT t.baseline FROM practice_pending_goal q JOIN practice_target t ON t.id=q.target '
                               'WHERE q.player=?', (grant.player_id,)):
        previous = json.loads(raw)
        select(previous['chart'], previous, True)
    for gap, previous in practice_gaps.pending(conn, grant):
        select(gap['chart'], previous, True)
    return anchors, adjacent


@measured('makina.prepare_score_evidence')
def prepare(grant, plan):
    """Verify and project native history with no ledger transaction open."""
    anchors, adjacent = plan
    histories = read_histories(grant, anchors)
    # Retain the requested chart set even for a chain with missing evidence.
    return ({key: (anchors[key], series) for key, series in histories.items()},
            evidence.capture_many(grant, adjacent) if adjacent else {})
