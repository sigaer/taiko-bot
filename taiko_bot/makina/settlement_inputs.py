"""Prepare scoped evidence from immutable native publications before reserving the writer."""
from collections import defaultdict
import json

from taiko_bot.runtime.request_timing import measured
from . import evidence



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
    for chart, raw in conn.execute('SELECT chart,observation FROM practice_evidence_gap WHERE player=?',
                                   (grant.player_id,)):
        select(chart, json.loads(raw), True)
    return anchors, adjacent


@measured('makina.prepare_score_evidence')
def prepare(grant, plan):
    """Verify and project native history with no ledger transaction open."""
    anchors, adjacent = plan
    histories = read_histories(grant, anchors)
    # Retain the requested chart set even for a chain with missing evidence.
    return ({key: (anchors[key], series) for key, series in histories.items()},
            evidence.capture_many(grant, adjacent) if adjacent else {})
