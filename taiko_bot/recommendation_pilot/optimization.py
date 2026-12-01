"""Versioned R1.1 experiment. Unverified positions are byte-equivalent M0 values.

No production evidence provider is registered: native R5.1.3 remains quarantined
until its identity, revision and statistical semantics are explicitly verified.
The dependency-injected contexts are frozen, decision-time evidence, not config
flags that turn missing evidence into a match.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite

from .cohort import RATING_DEFINITION, SCORE_DEFINITION
from .six_dimension import match

VERSION = 'bot-r1.1'


@dataclass(frozen=True)
class Binding:
    canonical_chart_id: str
    catalog_revision: str
    snapshot_revision: str
    chart_revision: str
    source_hash: str
    rating_definition: str
    score_definition: str
    verification_ref: str


def target_tiers(pb, original, ref, estimate):
    """Practice milestones bounded by an existing personal estimator, not forecasts.

    A returned point must pass the registered score evidence validator. The
    stable/PB estimates are based on personal comparable chart records; same-chart
    recent improvement is not a universal eligibility prerequisite.
    """
    empty = dict(daily=None, progress=None, stretch=None)
    values = (pb, original, estimate.get('stableScore'), estimate.get('pbScore'), estimate.get('scoreUpperBound'))
    if any(type(v) not in (int, float) or not isfinite(v) or v <= 0 for v in values):
        return empty
    pb, original, stable, upper, ceiling = values
    if original <= pb or upper < stable or max(pb, original, stable, upper) > ceiling:
        return empty
    # Q75 only bounds a supported optional step when it is above the player's PB.
    # A low group distribution never overrides personal evidence of higher ability.
    daily = min(original, stable)
    if pb < ref.q75 < daily:
        daily = ref.q75
    progress = min(max(original, stable), upper, stable * 1.02)
    stretch = min(max(original, progress), upper)
    def point(value):
        return int(value) if int(value) > pb else None
    return dict(daily=point(daily), progress=point(progress), stretch=point(stretch))


def run_optimization(rows, *, artifact=None, rating_position=None, catalog_revision='',
                     reference=None, features=None, table=(), bindings=None, contexts=None,
                     as_of=None):
    """Same M0 candidates for all models; only fully bound evidence can change a row.

    contexts is keyed by canonical ID, supplied by the authorized evidence adapter.
    It contains action/evidence plus optional estimate, never data from the cohort.
    """
    from .actionability import evaluate, target_hash
    baseline = deepcopy(list(rows))
    result = {m: deepcopy(baseline) for m in ('M0', 'M1', 'M2', 'M3')}
    if artifact is None or reference is None or as_of is None:
        return result
    features, bindings, contexts = features or {}, bindings or {}, contexts or {}
    ids = [artifact.canonical(r.get('song_id'), r.get('level')) for r in baseline]
    counts = Counter(ids)
    verified = {'M1': {}, 'M3': {}}
    for i, (row, canonical) in enumerate(zip(baseline, ids)):
        binding = bindings.get(canonical)
        context = contexts.get(canonical)
        if not canonical or counts[canonical] != 1 or not binding or not context:
            continue
        action = context.get('action', {})
        try:
            hash_valid = action.get('targetHash') == target_hash(action)
        except (TypeError, ValueError):
            hash_valid = False
        intent = action.get('intent')
        family = context.get('familyId')
        if (not hash_valid or intent not in ('score_improvement', 'crown_completion',
                'dimension_training', 'discovery', 'challenge')
                or not isinstance(family, str) or not family):
            continue
        crowns = {'full_combo': 'full_combo', 'fc': 'full_combo',
                  'dondaful': 'dondaful_combo', 'df': 'dondaful_combo'}
        expected_crown = crowns.get(row.get('target_key'))
        if ((expected_crown is not None and (intent != 'crown_completion' or action.get('subtype') != expected_crown))
                or (intent == 'crown_completion' and expected_crown != action.get('subtype'))):
            continue
        if row.get('target_score') is not None and intent != 'score_improvement':
            continue
        if (binding.canonical_chart_id != canonical or binding.catalog_revision != catalog_revision
                or binding.rating_definition != RATING_DEFINITION or binding.score_definition != SCORE_DEFINITION
                or not all((binding.chart_revision, binding.source_hash, binding.verification_ref))
                or action.get('canonicalChartId') != canonical
                or action.get('catalogRevision') != catalog_revision
                or action.get('sourceHash') != binding.source_hash
                or action.get('chartRevision') != binding.chart_revision):
            continue
        if action.get('intent') == 'score_improvement' and (
                action.get('target_score') != row.get('target_score')
                or context.get('evidence', {}).get('estimate', {}).get('currentBestScore') != row.get('score')):
            continue
        ref = artifact.lookup(canonical, RATING_DEFINITION, rating_position,
                              catalog_revision=catalog_revision, score_definition=SCORE_DEFINITION)
        if ref is None or ref.snapshot_revision != binding.snapshot_revision:
            continue
        fit = match(reference, features.get((row['song_id'], row['level'])), table)
        if fit is None:
            continue
        evaluation = evaluate(action, context.get('evidence', {}), as_of=as_of)
        calibrated_action, calibrated_evaluation = action, evaluation
        tiers = None
        if action.get('intent') == 'score_improvement' and action.get('subtype') == 'score_target':
            tiers = target_tiers(row.get('score'), row.get('target_score'), ref,
                                 context.get('evidence', {}).get('estimate', {}))
            pb_neighbors = context.get('evidence', {}).get('prediction', {}).get('pbNeighborCount')
            if type(pb_neighbors) is not int or pb_neighbors <= 0:
                tiers['progress'] = tiers['stretch'] = None
            if tiers['daily'] is not None:
                calibrated_action = dict(action, target_score=tiers['daily'])
                calibrated_action['targetHash'] = target_hash(calibrated_action)
                calibrated_evaluation = evaluate(calibrated_action, context.get('evidence', {}), as_of=as_of)
        for model in ('M1', 'M2', 'M3'):
            chosen_action, chosen_eval = ((action, evaluation) if model == 'M1'
                                         else (calibrated_action, calibrated_evaluation))
            # Calibration must pass the same type-specific evaluator afresh; a
            # guessed lower target cannot repair missing identity/sample evidence.
            if chosen_eval['readiness'] == 'not_actionable':
                continue
            result[model][i].update(cohort=ref.reference(), sixDimensionMatch=deepcopy(fit),
                action=deepcopy(chosen_action), actionability=deepcopy(chosen_eval), experimentVersion=VERSION,
                familyId=family, evidenceSource=binding.verification_ref)
            if model in verified:
                verified[model][i] = (ref, fit, context, chosen_eval)
            if model != 'M1' and tiers is not None:
                result[model][i]['targetTiers'] = tiers.copy()
                result[model][i]['suggestedTargetScore'] = chosen_action['target_score']
                result[model][i]['originalAction'] = deepcopy(action)
    # Preserve original strict/loose, played/unplayed and intent groups. Unknown
    # rows stay at their original indices, including all fields and formatting inputs.
    for model, model_verified in verified.items():
        def key(i):
            ref, fit, context, evaluation = model_verified[i]
            target = result[model][i].get('suggestedTargetScore', baseline[i].get('target_score'))
            cohort_band = 0 if target is not None and ref.q25 <= target <= ref.q75 else 1
            return (0 if evaluation['readiness'] == 'ready_now' else 1,
                    {'matched': 0, 'lighter': 1, 'bounded-gap': 2, 'over-demand': 3}[fit['band']],
                    cohort_band, fit['focusDistance'], fit['worstRatio'], i)
        groups = {}
        for i in model_verified:
            row = baseline[i]
            group = (row.get('is_in_strict_range'), row.get('is_unplayed'), row.get('target_key'))
            groups.setdefault(group, []).append(i)
        for indices in groups.values():
            ordered = _diversify(sorted(indices, key=key), key, model_verified, baseline)
            moving = [result[model][i] for i in ordered]
            for i, row in zip(indices, moving):
                result[model][i] = row
    return result


def _diversify(indices, key, verified, rows):
    output = []
    while indices:
        band = key(indices[0])[:2]
        remaining = [i for i in indices if key(i)[:2] == band]
        used_families, used_levels = set(), set()
        while remaining:
            pick = min(remaining, key=lambda i: (
                verified[i][2].get('familyId', str(rows[i]['song_id'])) in used_families,
                rows[i]['level'] in used_levels, key(i)))
            output.append(pick)
            used_families.add(verified[pick][2].get('familyId', str(rows[pick]['song_id'])))
            used_levels.add(rows[pick]['level'])
            remaining.remove(pick)
            indices.remove(pick)
    return output
