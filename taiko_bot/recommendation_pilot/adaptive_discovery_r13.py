"""Bounded replacement search. M0 and R1.2 are immutable comparison outputs."""
from copy import deepcopy
from datetime import datetime
from itertools import islice

from .actionability import compose_priority
from .decision_r12 import run_refinement, bound_context, _completed
from .review_adapter_r12 import digest

MAX_POOL = 60


def chart_key(row):
    return row.get('song_id'), row.get('level')


def run_adaptive(rows, *, contexts=None, candidate_pool=(), candidate_contexts=None,
                 player_evidence=None, target_dimension=None,
                 as_of, limit=20):
    """Evaluate independent alternatives only after a veto/priority concern.

    Pools come from the existing candidate generator with an expanded limit.
    Expensive extraction occurs outside runtime in a bound, bounded artifact.
    Context keys are full row hashes; an input change cannot inherit evidence.
    No new target score or training fact is created by this orchestration.
    """
    from .training_match_r13 import evaluate_training_match
    from .cohort_evidence_r12 import evaluate_cohort
    if not isinstance(as_of, datetime) or not as_of.tzinfo:
        raise ValueError('Timezone-aware as_of required')
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError('Bounded display limit required')
    baseline = deepcopy(list(rows))
    contexts = contexts if isinstance(contexts, dict) else {}
    candidate_contexts = candidate_contexts if isinstance(candidate_contexts, dict) else {}
    player_evidence = player_evidence if isinstance(player_evidence, dict) else {}
    if not isinstance(player_evidence.get('scope', {}), dict):
        player_evidence = {}
    r12 = run_refinement(baseline, contexts=contexts, as_of=as_of)['R1.2-C']
    seed = deepcopy(r12)
    original_by_key = {chart_key(row): row for row in baseline}
    bound = {key: bound_context(row, contexts.get(digest(row)), as_of)
             for key, row in original_by_key.items()}
    kept = []
    for row in seed:
        result = deepcopy(row)
        result['adaptive'] = dict(version='bot-r1.3', role='retained')
        kept.append(result)
    def low_priority(row):
        return row.get('refinement', {}).get('decision', {}).get('priority') == 'deprioritized'
    kept.sort(key=low_priority)  # stable partition, no weighted total
    vacancies = max(0, min(limit, len(baseline)) - len(kept))
    # Only technical/target concerns trigger new search. Existing R1.2 interest
    # behavior remains a frozen comparison, not a new R1.3 interest model.
    technical_concerns = {'TRAINING_OR_TECHNICAL_LIMITATION', 'OWNER_ACTION_TOO_HIGH', 'OWNER_ACTION_TOO_LOW'}
    def replaceable(row):
        return bool(technical_concerns.intersection(row.get('refinement', {}).get('decision', {}).get('reasonCodes', [])))
    concerns = sum(replaceable(row) for row in kept)
    requested = min(limit, vacancies + concerns)
    trace = dict(triggered=requested > 0, requestedSlots=requested, considered=0,
                 poolLimit=MAX_POOL, decisions=[], replacements=0, status='not_needed')
    compared = {'M0': deepcopy(baseline), 'R1.2': deepcopy(r12), 'R1.3': kept[:limit]}
    if not requested:
        return dict(models=compared, discovery=trace)
    if target_dimension not in ('stamina', 'speed', 'complex', 'rhythm', 'accuracy_power', 'daigouryoku'):
        trace['status'] = 'dedicated_replacement_provider_unavailable'
        return dict(models=compared, discovery=trace)
    original_keys = set(original_by_key)
    used_families = {ctx['familyId'] for ctx in bound.values() if isinstance(ctx.get('familyId'), str) and ctx['familyId']}
    used_canonical = {ctx['scope']['canonicalChartId'] for ctx in bound.values() if ctx}
    seen = set(original_keys)
    eligible = []
    pool = candidate_pool() if callable(candidate_pool) else candidate_pool
    pool = list(islice(iter(pool),MAX_POOL))
    from .six_dimension_r13 import rank_pool
    matches = {}
    for candidate in candidate_contexts.values():
        if isinstance(candidate, dict) and isinstance(candidate.get('scope'), dict):
            canonical=candidate['scope'].get('canonicalChartId')
            if isinstance(canonical,str): matches[canonical]=candidate.get('sixDimensionMatch')
    pool = rank_pool(pool, matches, limit=MAX_POOL)
    for row in pool:
        key = chart_key(row)
        trace['considered'] += 1
        entry = dict(songId=key[0], level=key[1], eligible=False, reasonCodes=[])
        trace['decisions'].append(entry)
        if key in seen:
            entry['reasonCodes'] = ['ALREADY_IN_ORIGINAL_OR_DUPLICATE_POOL']; continue
        seen.add(key)
        candidate = candidate_contexts.get(digest(row))
        if not isinstance(candidate, dict) or candidate.get('candidateSha256') != digest(row):
            entry['reasonCodes'] = ['INDEPENDENT_CANDIDATE_EVIDENCE_MISSING']; continue
        identity = candidate.get('identity', {})
        scope = candidate.get('scope', {})
        if (not isinstance(identity, dict) or not isinstance(scope, dict)
                or identity.get('songId') != key[0] or identity.get('level') != key[1]
                or not isinstance(identity.get('canonicalChartId'),str) or not identity['canonicalChartId'] or identity['canonicalChartId'] != scope.get('canonicalChartId')
                or candidate.get('availability') != 'active' or not isinstance(candidate.get('familyId'),str) or not candidate['familyId']
                or scope.get('catalogRevision') != (player_evidence or {}).get('scope', {}).get('catalogRevision')
                or scope.get('scoreRevision') != (player_evidence or {}).get('scope', {}).get('scoreRevision')
                or candidate.get('currentPB') != row.get('score')
                or candidate.get('targetScore') != row.get('target_score')):
            entry['reasonCodes'] = ['CANDIDATE_IDENTITY_OR_SNAPSHOT_UNVERIFIED']; continue
        if candidate['familyId'] in used_families or scope.get('canonicalChartId') in used_canonical:
            entry['reasonCodes'] = ['ORIGINAL_OR_SELECTED_SONG_FAMILY']; continue
        if not isinstance(candidate.get('crown',{}),dict):
            entry['reasonCodes'] = ['CROWN_STATE_INVALID']; continue
        if _completed(row, candidate):
            entry['reasonCodes'] = ['TARGET_ALREADY_ACHIEVED']; continue
        matching = candidate.get('sixDimensionMatch', {})
        from .six_dimension_r13 import VERSION as MATCH_VERSION
        if not isinstance(matching, dict) or matching.get('status') != 'available' or matching.get('version')!=MATCH_VERSION:
            entry['reasonCodes'] = ['NORMALIZED_SIX_DIMENSION_MATCH_UNKNOWN']; continue
        if matching.get('targetDimension') != ('big_song' if target_dimension=='daigouryoku' else target_dimension) or matching.get('band') == 'over-demand':
            entry['reasonCodes'] = ['NORMALIZED_CAPABILITY_MISMATCH']; continue
        cohort_args = candidate.get('cohortArguments', {})
        if not isinstance(cohort_args, dict) or set(cohort_args)-{'artifact','binding','rating_position','catalog_revision','contract'}:
            entry['reasonCodes'] = ['COHORT_CONTEXT_INVALID']; continue
        personal = deepcopy(player_evidence)
        for key in ('prerequisites','ratingGrowth'):
            if key in candidate: personal[key]=candidate[key]
        training = evaluate_training_match(candidate, target_dimension=target_dimension,
                                           player_evidence=personal, as_of=as_of)
        cohort = evaluate_cohort(dict(row, **{k:scope[k] for k in ('canonicalChartId','chartRevision','sourceHash') if k in scope}),
                                 as_of=as_of, **cohort_args)
        entry.update(training=training, cohort=cohort, sixDimensionMatch=candidate.get('sixDimensionMatch'))
        entry['reasonCodes'] = [reason for key in ('skillStimulus','technicalRelevance','difficultyFit','prerequisites')
                                if training[key]['status']!='supported' for reason in training[key]['reasonCodes']]
        if not training.get('eligibleReplacement'):
            continue
        estimate=candidate.get('evidence',{}).get('estimate',{})
        if not isinstance(estimate,dict) or estimate.get('currentBestScore')!=row.get('score'):
            entry['reasonCodes'].append('PERSONAL_LOAD_FIT_PB_MISMATCH');continue
        # The registered evaluator result (not our feature score) is required.
        actionability = training.get('actionability')
        if not isinstance(actionability, dict) or actionability.get('readiness') not in ('ready_now', 'reasonable_stretch'):
            entry['reasonCodes'].append('DEDICATED_ACTION_EVIDENCE_MISSING'); continue
        result = deepcopy(row)
        result.update(action=deepcopy(candidate['action']), actionability=deepcopy(actionability),
                      familyId=candidate['familyId'])
        result['adaptive'] = dict(version='bot-r1.3', role='replacement', training=training,
            cohort=cohort, sixDimensionMatch=candidate.get('sixDimensionMatch'),
            canonicalChartId=scope['canonicalChartId'], evidenceRefs=training.get('evidenceRefs', []))
        eligible.append(result)
        used_families.add(candidate['familyId'])
        used_canonical.add(scope['canonicalChartId'])
        entry['eligible'] = True
    # A replacement batch itself satisfies the same 50% hard gate. Standalone
    # stretch never fills a hole. No thresholds fall when the pool is exhausted.
    selected = compose_priority(eligible, limit=requested)
    selected_keys = {chart_key(row) for row in selected}
    for entry in trace['decisions']:
        entry['selected'] = (entry['songId'], entry['level']) in selected_keys
        if entry['eligible'] and not entry['selected']:
            entry['reasonCodes'].append('PRIORITY_GATE_DIVERSITY_OR_LIMIT')
    # Fill holes first; replace lowest-priority originals only with independently
    # accepted actions. Never remove a normal original simply to change the list.
    remove_count = max(0, len(selected) - vacancies)
    for index in range(len(kept) - 1, -1, -1):
        if remove_count and replaceable(kept[index]):
            kept.pop(index); remove_count -= 1
    compared['R1.3'] = (selected + kept)[:limit]
    trace.update(replacements=len(selected), status='replacements_selected' if selected else 'insufficient_independent_evidence')
    return dict(models=compared, discovery=trace)
