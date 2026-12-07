"""Explain the mature-Core and local PB decisions per chart in a private R3 replay."""
from datetime import datetime

from taiko_bot.portfolio import r3_quality_scores as scores


def trace(data, pool, shown):
    _, sources, scored, _, original, retained, _ = data.scoring['inputs']
    at = datetime.fromisoformat(scored.as_of)
    native = data.current['_meta'].get('source') == 'wahlap'
    groups = scores.local_rows(scored.charts, sources, data.index, at) if native else {}
    in_core = {a.chart_id for a in (*original, *retained) if a.module == 'pb'}
    offered = {a['chart_id']: a for a in pool if a['module'] == 'pb'}
    visible = {a['chart_id'] for a in shown if a['module'] == 'pb'}
    rows = []
    for c in scored.charts:
        cid = c.chart_id
        raw = sources[cid]
        if not raw or not c.current_pb:
            continue
        dec = c.evidence.get('decision', {})
        slot = dec.get('targets', {}).get('stable', {})
        core_target = slot.get('executableTarget')
        entry, reason = scores.local_entry(c, raw, data.index[cid], at)
        local = data.scoring['local'].get(cid)
        count = 0
        if not native:
            reason = 'unknown_native_practice_time'
        elif entry:
            peers = groups[c.course, c.stars] + groups.get((c.course, c.stars + 1), [])
            count = len({peer.family for peer, _, _ in scores.nearby(entry, peers)})
            if not local:
                reason = 'too_few_comparable_families' if count < 3 else 'dispersed_peer_scores'
            elif local['localUpper'] <= c.current_pb:
                reason = 'no_positive_local_gain'
            elif local['localUpper'] < scores.REFERENCE:
                reason = 'local_target_below_floor'
            elif not scores.local_pb(c, local, True):
                reason = 'local_gain_below_minimum'
            elif dec.get('confidence') in ('High', 'Medium', 'Low'):
                reason = 'mature_decision_takes_precedence'
            else:
                reason = 'supported_local_target'
        action = offered.get(cid)
        if action:
            verdict = 'admitted'
        elif core_target is not None and core_target < scores.REFERENCE:
            verdict = 'core_target_below_floor'
        else:
            verdict = reason
        rows.append(dict(chart=cid, title=c.title, currentPB=c.current_pb, course=c.course,
                         coreConfidence=dec.get('confidence'), coreTarget=core_target,
                         coreReasons=list(slot.get('reasons', ())), coreCandidate=cid in in_core,
                         comparableFamilies=count, localReason=reason,
                         localTarget=local['localUpper'] if local else None,
                         localIQR=local['localIQR'] if local else None,
                         target=action['target'] if action else None, visible=cid in visible,
                         verdict=verdict))
    return rows
