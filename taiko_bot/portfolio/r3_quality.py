"""Candidate-only PB, next badge and crown pools for R3 paired arms."""
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone

from . import accepted_scores, flag, flag_fit, pb, peer_difficulty
from .contracts import ModuleResult
from .inputs import action_row
from .r3_quality_crown import crown_pool
from . import r3_quality_scores as scores
from .score_inputs import score_charts
from .scoring_policy import offline_roll_policy


def generate(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor,
             archive, player, observed_at, *, expand=True, strict=True, diagnostics=None, prepared=None,
             prepare_evidence=None, prepare_special=None):
    if diagnostics is None:
        diagnostics = {}
    diagnostics.update({module: dict(evaluable=0, admitted=0, excluded={}) for module in ('pb','flag','crown')})
    if not current['songs']:
        if prepare_evidence:
            prepare_evidence()
        return []
    with offline_roll_policy():
        return _generate(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor,
                         archive, player, observed_at, expand=expand, strict=strict, diagnostics=diagnostics,
                         cache={} if prepared is None else prepared, prepare_evidence=prepare_evidence,
                         prepare_special=prepare_special)


def _generate(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor,
              archive, player, observed_at, *, expand, strict, diagnostics, cache, prepare_evidence, prepare_special):
    as_of = datetime.fromisoformat(snapshot.as_of)
    cutoff = datetime.fromtimestamp(observed_at, timezone.utc)
    if cutoff > as_of:
        if prepare_evidence:
            prepare_evidence()
        return []
    source = (current.get('_meta') or {}).get('source')
    scope = (player, observed_at, id(current), id(index), id(profile), id(families), id(rhythm),
             id(descriptor), id(archive), str(songs))
    if cache and (cache['snapshot'] is not snapshot or cache['scope'] != scope or cache['cohort'] != cohort):
        raise ValueError('R3 score input scope changed across experimental arms')
    if not cache:
        cache.update(snapshot=snapshot, scope=scope, cohort=cohort,
                     inputs=_prepare(snapshot, current, songs, index, profile, families, cohort, rhythm,
                                     descriptor, archive, player, cutoff, prepare_evidence, prepare_special))
    played, sources, scored, charts, original, retained, crown_material = cache['inputs']
    pbs, flags = {}, {}
    # A retained historical target cannot displace a currently qualified fresh action.
    for a in (*retained, *original):
        chart, raw = charts[a.chart_id], sources[a.chart_id]
        if not raw:
            continue
        if a.module == 'pb':
            if not strict or scores.valid_pb(a, chart, scores.score_ceiling(raw)):
                pbs.setdefault(a.chart_id, a)
        else:
            step = scores.next_badge(chart.record, raw, source)
            if (step and a.lifecycle.threshold == step[0] and a.target == step[2]
                    and (not strict or a.target >= scores.REFERENCE)):
                flags.setdefault(a.chart_id, a)
    if expand:
        if 'local' not in cache:
            # Hiroba's update_datetime is scraper time, not proof of recent practice.
            groups = scores.local_rows(scored.charts, sources, index, as_of) if source == 'wahlap' else {}
            local, badges, badge_local = {}, {}, {}
            for (course, stars), entries in groups.items():
                peers = entries + groups.get((course, stars + 1), [])
                badge_peers = [e for e in peers if sources[e[0].chart_id].get('branching') is False]
                for entry in entries:
                    chart = entry[0]
                    cid = chart.chart_id
                    if support := scores.local_support(entry, peers):
                        local[cid] = support
                    if sources[cid].get('branching') is not False:
                        continue
                    # Badge transfers retain their own, explicit route metadata requirement.
                    if len(badge_peers) == len(peers):
                        badge_support = local.get(cid)
                    else:
                        badge_support = scores.local_support(entry, badge_peers)
                    if badge_support:
                        badge_local[cid] = badge_support
                    step = scores.next_badge(chart.record, sources[cid], source)
                    if support := scores.local_badge_support(entry, badge_peers, step):
                        badges[cid] = support
            cache.update(local=local, badges=badges, badge_local=badge_local)
        local = cache['local']
        for cid, support in local.items():
            chart = charts[cid]
            decision = chart.evidence.get('decision', {})
            if cid not in pbs and decision.get('confidence') not in ('High', 'Medium', 'Low'):
                action = scores.local_pb(chart, support, strict)
                if action:
                    pbs[cid] = action
        for chart in scored.charts:
            raw = sources[chart.chart_id]
            if not raw or chart.chart_id in flags:
                continue
            step = scores.next_badge(chart.record, raw, source)
            if step:
                support = cache['badges'].get(chart.chart_id) or cache['badge_local'].get(chart.chart_id)
                action = scores.badge_action(chart, raw, step, support, strict, as_of)
                if action:
                    flags[chart.chart_id] = action
    if expand and strict:
        # Available only while composing this request. Never serialize raw prediction inputs.
        cache['pb_evidence'] = {cid: charts[cid].evidence['prediction']['V1']['evidence']
                                for cid, action in pbs.items() if action.evidence.b4}
    flags = {cid: a for cid, a in flags.items() if peer_difficulty.reachable(charts[cid], a.target)}
    eligible_flags = flag_fit.calibrate(scored, ModuleResult('flag', tuple(flags.values()), {})).candidates
    if strict not in cache.setdefault('crowns', {}):
        cache['crowns'][strict] = crown_pool(played, current, sources, index, strict, crown_material)
    crowns = cache['crowns'][strict]
    _diagnose(charts, sources, pbs, eligible_flags, crowns, source, strict, diagnostics)
    result = []
    for action in (*pbs.values(), *eligible_flags, *crowns):
        chart = charts[action.chart_id]
        row = action_row(chart, action)
        row['currentScore'] = chart.current_pb
        result.append(row)
    return result


def _prepare(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor,
             archive, player, cutoff, prepare_evidence=None, prepare_special=None):
    from .achievement_p2 import prepare as prepare_crowns
    played = replace(snapshot, charts=[c for c in snapshot.charts if c.record])
    catalog = scores.metadata(songs)
    sources = {c.chart_id: scores.bound_metadata(c, index[c.chart_id], catalog) for c in played.charts}
    # These inputs depend on the original Publication only. Build them while
    # the children calibrate, before consulting the final per-chart decisions.
    crowns = flag_profile = None

    def prepare_targets():
        nonlocal crowns, flag_profile
        crowns = prepare_crowns(played, records=current['songs'], songs_dir=songs, feedback={})
        flag_profile = flag._profile(current['songs'], songs, datetime.fromisoformat(snapshot.as_of).date())
        if prepare_special:
            prepare_special()

    scored = score_charts(played, current, songs, families, cohort, rhythm,
                          descriptor.get('reviewedFamilies', []), cutoff, prepare=prepare_evidence,
                          prepare_targets=prepare_targets)
    axes, ratings, _, v2 = profile
    fit = flag_fit.prepare(scored, axes=axes, ratings=ratings, rating_v2=v2['ratingV2'], structures=index)
    old_flags = flag.prepare(scored, records=current['songs'], songs_dir=songs, profile=flag_profile)
    scored = replace(scored, context=dict(flag_rows=old_flags, flag_fit=fit))
    original = (*pb.generate(scored).candidates, *flag.generate(scored).candidates)
    retained = accepted_scores.protect(scored, player, archive, original)
    charts = {c.chart_id:c for c in scored.charts}
    return played, sources, scored, charts, original, retained, crowns


def _diagnose(charts, sources, pbs, flags, crowns, source, strict, diagnostics):
    from .crown import next_crown
    admitted = {'pb': set(pbs), 'flag': {a.chart_id for a in flags}, 'crown': {a.chart_id for a in crowns}}
    excluded = {m: Counter() for m in admitted}
    for chart in charts.values():
        cid, raw = chart.chart_id, sources[chart.chart_id]
        for module in admitted:
            if not raw:
                excluded[module]['missing_bound_scoring_metadata'] += 1
                continue
            if module in ('pb','flag') and not chart.current_pb:
                excluded[module]['missing_positive_pb'] += 1
                continue
            step = scores.next_badge(chart.record,raw,source) if module == 'flag' else None
            if module == 'flag' and not step:
                excluded[module]['unknown_top_rank_or_invalid_lines'] += 1
                continue
            if module == 'crown' and not next_crown(chart.record):
                excluded[module]['unknown_or_completed_crown'] += 1
                continue
            diagnostics[module]['evaluable'] += 1
            if cid in admitted[module]:
                continue
            if module == 'flag' and step[2] <= chart.current_pb:
                reason = 'next_line_already_exceeded'
            elif module == 'flag' and strict and step[2] < scores.REFERENCE:
                reason = 'low_score_without_clear_calibration'
            elif module == 'flag' and not peer_difficulty.reachable(chart, step[2]):
                reason = 'peers_far_below_this_line'
            elif module == 'pb':
                proposal = chart.evidence.get('decision',{}).get('targets',{}).get('stable',{}).get('executableTarget')
                reason = ('low_score_without_clear_calibration' if strict and proposal and proposal < scores.REFERENCE
                          else 'no_supported_valuable_target_or_outranked_family')
            else:
                reason = 'insufficient_independent_action_evidence_or_fit'
            excluded[module][reason] += 1
    for module, ids in admitted.items():
        diagnostics[module].update(admitted=len(ids), excluded=dict(excluded[module]))
