"""R1.9.1 bounded target refinement over immutable R1.9 predictions and evidence."""
from copy import deepcopy
from .actionability_r18 import target_action
from .pb_recommendation_r173 import supported
from .cohort_confidence_r19 import cohort_summary
from .evidence_r191 import independent_support, negative_signals, replicated_neutral
from .intelligence_r19 import number


def hundred(value):
    return int(value // 100) * 100


def refine(row, previous, predictions, quality, fit, structure, residuals, *, as_of, owner_feedback=()):
    """The new layer never edits predictors, calibration labels or historical output.

    Lower-confidence stable bounds retain the V1 PB-to-stable gap. High simple
    challenges can use the empirical Q75 residual above the chosen model center,
    bounded by both model intervals, unchanged Core and original B4. Quantile level
    is a declared challenge policy, not a learned personal success probability.
    """
    return refine_owned(row, deepcopy(previous), predictions, quality, fit, structure, residuals,
                        as_of=as_of, owner_feedback=owner_feedback)


def refine_owned(row, d, predictions, quality, fit, structure, residuals, *, as_of, owner_feedback=()):
    """Consume a fresh select_targets result. Only edit its own gate and targets.

    The score worker never exposes the intermediate decision. Keep read-only
    inputs such as personalRhythm shared through pickle and per-chart freezing.
    """
    support = independent_support(predictions, quality)
    negative = negative_signals(fit, quality)
    credible = [n for n, s in support.items() if s['valid']]
    if not credible:
        d['confidence'] = 'Low' if any(q.get('status') == 'poor' for q in quality.values()) else 'Insufficient'
    elif d['confidence'] == 'High' and not (all(s['strong'] for s in support.values()) and d['agreement']['state'] == 'Agreement'):
        d['confidence'] = 'Medium'
    if negative and credible:
        d['confidence'] = 'Low'
    if not number(row.get('scoreCeiling')) or row['currentPB'] > row['scoreCeiling']:
        d['confidence'] = 'Insufficient'
    retained = any(r['verdict'] in ('accepted', 'broadly_accepted') for r in owner_feedback)
    changes = []
    proposed = {k: t['executableTarget'] for k, t in d['targets'].items()}
    if negative:
        for kind in proposed:
            if proposed[kind] is not None:
                changes.append(dict(kind=kind, reason='unresolved_negative_structure_residual', before=proposed[kind], proposed=None))
            proposed[kind] = None
            d['targets'][kind]['reasons'].append('unresolved_negative_structure_residual')
    elif d['confidence'] == 'Medium' and proposed['stable'] is not None:
        candidates = sorted(credible, key=lambda n: (quality[n]['medianAbsoluteNormalizedError'],
            -len(predictions[n].get('neighborFamilies', [])), n))
        v1 = predictions.get('V1', {})
        if 'V1' in credible and number(v1.get('stableScoreEstimate')) and number(v1.get('predictedPB')):
            source = candidates[0]
            gap = max(0, v1['predictedPB'] - v1['stableScoreEstimate'])
            bound = hundred(quality[source]['interval'][0] - gap)
            old = proposed['stable']; proposed['stable'] = min(old, bound)
            if proposed['stable'] != old:
                changes.append(dict(kind='stable', reason='medium_error_lower_bound_preserves_v1_stable_gap',
                    before=old, proposed=proposed['stable'], intervalSource=source,
                    pbLowerBound=quality[source]['interval'][0], v1StableGap=gap))
        else:
            proposed['stable'] = None
            d['targets']['stable']['reasons'].append('independent_v1_stable_evidence_missing')
    challenge_evidence = dict(eligible=False, ownerAcceptedTargetRetained=retained)
    if (not negative and not retained and d['confidence'] == 'High'
            and structure['eligible'] and replicated_neutral(fit)
            and all(s['strong'] for s in support.values()) and d['agreement']['state'] == 'Agreement'):
        source = d['targets']['pb_challenge'].get('sourceModel')
        errors = residuals.get(source, {})
        q = quality.get(source, {})
        v1 = predictions.get('V1', {})
        if (errors.get('familyCount', 0) >= 5 and number(errors.get('q75')) and errors['q75'] > 0
                and number(v1.get('stableScoreEstimate')) and number(v1.get('predictedPB'))):
            center = q['correctedPB']
            raw = hundred(center + errors['q75'] * row['scoreCeiling'])
            bounds = dict(selectedIntervalUpper=q['interval'][1],
                otherIntervalUpper=quality['V2' if source == 'V1' else 'V1']['interval'][1],
                originalCorePB=v1['predictedPB'], originalB4Stretch=hundred(v1['stableScoreEstimate'] * 1.02),
                core20IPSCeiling=row['scoreCeiling'])
            target = hundred(min(raw, *bounds.values()))
            old = proposed['pb_challenge']
            challenge_evidence = dict(eligible=True, sourceModel=source, correctedCenter=center,
                residualQ75=errors['q75'], familyCount=errors['familyCount'], rawProposal=raw,
                boundedProposal=target, bounds=bounds, residualFamilies=errors['families'],
                notSuccessProbability=True, masteryEstablished=False)
            if target > max(old or 0, proposed['stable'] or 0, row['currentPB']):
                proposed['pb_challenge'] = target
                changes.append(dict(kind='pb_challenge', reason='simple_structure_empirical_challenge_quantile',
                    before=old, proposed=target, sourceModel=source))
    # Enforce final targets uniformly, including unchanged/owner-retained proposals.
    crossing_audit = []
    for kind, target in proposed.items():
        t = d['targets'][kind]
        t['rawTarget'] = target
        changed = target != t['executableTarget']
        if changed and target is not None:
            # Old diagnostic reasons describe old proposals, not this new target.
            t['reasons'] = []
        if d['confidence'] in ('Low', 'Insufficient'):
            target = None
            t['reasons'].append('confidence_'+d['confidence'].lower())
        if target is not None and not (row['currentPB'] < target <= row['scoreCeiling']):
            t['reasons'].append('no_positive_supported_stable_gain' if target <= row['currentPB'] else 'core_20ips_score_constraint')
            target = None
        if target is not None and kind == 'stable':
            if ('V1' not in credible or not number(predictions['V1'].get('stableScoreEstimate'))
                    or target > predictions['V1']['stableScoreEstimate']):
                target = None; t['reasons'].append('v2_proxy_cannot_supply_stable_evidence')
        cohort = cohort_summary(row.get('cohort', {}), row['currentPB'],
            stable=target if kind == 'stable' else None, challenge=target if kind == 'pb_challenge' else None)
        crosses = cohort['crossing']['stable' if kind == 'stable' else 'challenge']
        crossing_supported = (d['confidence'] == 'High' and all(s['strong'] for s in support.values())
            and d['agreement']['state'] == 'Agreement' and replicated_neutral(fit) and not negative)
        crossing_audit.append(dict(kind=kind, proposedTarget=target, crossesQ25ToQ75=crosses,
            personalEvidenceSufficient=crossing_supported, blocked=crosses and not crossing_supported))
        t['crossesQ25ToQ75'] = crosses
        if crosses and not crossing_supported:
            target = None; t['reasons'].append('cohort_crossing_missing_independent_personal_support')
        action = target_action(dict(row, prediction=predictions['V1']), target, kind, as_of) if target is not None else None
        if target is not None and not supported(action):
            target = None; action = None; t['reasons'].append('original_b4_target_not_supported')
        t.update(executableTarget=target, action=action, b4=action['actionability'] if action else None,
                 chosenTarget=target, targetPosition=cohort_summary(row.get('cohort', {}), row['currentPB'], stable=target)['positions']['stable'])
        t['reasons'] = list(dict.fromkeys(t['reasons']))
    stable, challenge = (d['targets'][k]['executableTarget'] for k in ('stable', 'pb_challenge'))
    if stable is not None and challenge is not None and challenge <= stable:
        d['targets']['pb_challenge'].update(executableTarget=None, action=None, b4=None, chosenTarget=None, targetPosition='unknown')
        d['targets']['pb_challenge']['reasons'].append('no_distinct_challenge_above_stable_target')
    d['cohort'] = cohort_summary(row.get('cohort', {}), row['currentPB'],
        d['targets']['stable']['executableTarget'], d['targets']['pb_challenge']['executableTarget'])
    d['evidence'].update(level=d['confidence'])
    d['evidence']['components'].update(IndependentModelSupport=support,
        UnresolvedNegativeStructure=negative, TechnicalMastery='not_established_by_residual_normality')
    d['acceptance'] = dict(version='R1.9.1', changes=changes, negativeStructureEvidence=negative,
        simpleStructure=structure, challengeEvidence=challenge_evidence, cohortAudit=crossing_audit,
        ownerAcceptedTargetRetained=retained, stableSemantics='V1-only stable estimate constrained by independent PB error and V1 stability gap',
        confidenceSemantics='evidence quality; not a personal success probability or proof of technical mastery')
    return d
