"""Prepare scoped evidence from immutable native publications before reserving the writer."""
from collections import defaultdict
import json

from taiko_bot.runtime.request_timing import measured
from . import evidence

from .native_history import MAX_PUBLICATIONS


def read_histories(grant, anchors):
    if not anchors:
        return {}
    # Several targets may start at different points in the same chain. A
    # verified chain proves any suffix whose exact anchor pointer matches.
    ordered = sorted(anchors)
    eligible = [a for a in ordered if 0 < grant.sequence - a[0] <= MAX_PUBLICATIONS]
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


def select_inputs(conn, grant):
    """Cache only observations, scoped to this native grant and these anchors.

    The writer repeats target and observation selection, so a concurrent receipt
    or newly advanced cursor can never be consumed against stale prepared state.
    """
    anchors = defaultdict(set)
    adjacent = set()
    def select(chart, previous, include_adjacent):
        if previous['publication'] == grant.publication_id:
            return
        if include_adjacent or previous['sequence'] + 1 < grant.sequence:
            anchors[previous['sequence'], previous['publication']].add(chart)
        else:
            adjacent.add(chart)

    for chart, raw in conn.execute('SELECT chart,observation FROM practice_observation WHERE player=?',
                                   (grant.player_id,)):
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
