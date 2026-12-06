"""Apply next-DF eligibility before allocating any crown seats."""
from dataclasses import replace
from datetime import datetime, timedelta

from . import achievement_p2
from .crown import _count, _verified_attempts, next_crown
from .outcomes import source_time


def df_numeric(good, ok, ng, notes, *, max_ok=3, max_permille=5):
    return (all(type(v) is int and v >= 0 for v in (good, ok, ng, notes))
            and notes > 0 and good + ok + ng == notes and ng == 0 and ok > 0
            and (max_ok is None or ok <= max_ok)
            and (max_permille is None or 1000 * ok <= max_permille * notes))


def df_observation(snapshot, chart, raw, structure, source):
    if (next_crown(chart.record) != 'dondaful_combo' or not raw or raw.get('branching') is not False
            or structure.get('error') or not structure.get('sourceHash')
            or raw['max_combo'] != structure.get('notes')):
        return None
    notes = raw['max_combo']
    now = datetime.fromisoformat(snapshot.as_of)
    attempts = []
    if _verified_attempts(snapshot, chart, 'dondaful_combo'):
        facts = chart.evidence['crown_attempts']['evidence']
        if facts['scope'].get('sourceHash') == structure['sourceHash']:
            attempts = [(a.get('good'), a.get('ok'), a.get('ng'), a.get('occurredAt'))
                        for a in facts['attempts'] if a.get('total') == notes]
    if (source == 'wahlap' and _count(chart.record, 'stage_cnt') == 1
            and _count(chart.record, 'full_combo_cnt') == 1 and _count(chart.record, 'combo_cnt') == notes):
        attempts.append(tuple(_count(chart.record, k) for k in ('good_cnt', 'ok_cnt', 'ng_cnt'))
                        + (chart.record.get('update_datetime'),))
    observed = []
    for good, ok, ng, at in attempts:
        played = source_time(at)
        if played and now-timedelta(days=90) <= played <= now and df_numeric(good, ok, ng, notes):
            observed.append((played, ok))
    if observed:
        at, ok = max(observed)
        return dict(ok=ok, notes=notes, ng=0, sourceHash=structure['sourceHash'],
                    playedAt=at.isoformat(), evidenceValidUntil=(at+timedelta(days=90)).isoformat())


def crown_pool(snapshot, current, sources, structures, strict, material):
    if not strict:
        return achievement_p2.generate(replace(snapshot, context={'achievement_p2':material}), reserves=True).candidates
    candidates = []
    for chart in snapshot.charts:
        kind = next_crown(chart.record)
        if not kind or not sources.get(chart.chart_id):
            continue
        b4 = _verified_attempts(snapshot, chart, kind)
        core = material['rows'].get(chart.chart_id, {}).get('core') or {}
        if kind == 'clear':
            core = achievement_p2._clear_observation(snapshot, chart) or {}
            if not core:
                continue
        if not core and not b4:
            continue
        obs = None
        if kind == 'dondaful_combo':
            obs = df_observation(snapshot, chart, sources[chart.chart_id], structures[chart.chart_id],
                                 (current.get('_meta') or {}).get('source'))
            if not obs or not core:
                continue
        action = achievement_p2._action(snapshot, chart, kind, core, b4, None)
        if obs:
            action = replace(action, evidence=replace(action.evidence,
                details=dict(action.evidence.details, dfAttempt=obs, evidenceValidUntil=obs['evidenceValidUntil'])))
        ready = b4.get('actionability', {}).get('readiness')
        # Compare evidence across types first. Order comparable DF observations by absolute and relative gap.
        evidence_rank = {'ready_now': 0, 'reasonable_stretch': 1}.get(ready, 2)
        if kind == 'dondaful_combo':
            gap = obs['ok'] / obs['notes']
        elif kind == 'full_combo':
            raw_gap = material['rows'][chart.chart_id]['remaining_gap'] or {}
            gap = max(raw_gap.get('bad', 0), raw_gap.get('combo_gap', 0)) / sources[chart.chart_id]['max_combo']
        else:
            gap = core['primary']
        key = (evidence_rank, gap, obs['ok'] if obs else 0, -core.get('index', 0), chart.chart_id)
        candidates.append((key, action))
    return [a for _, a in sorted(candidates, key=lambda pair: pair[0])]
