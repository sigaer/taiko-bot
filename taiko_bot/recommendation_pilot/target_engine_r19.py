"""Select one supported model by empirical error, never average/min forecasts."""
from copy import deepcopy
from .cohort_confidence_r19 import cohort_summary, confidence, model_agreement
from .intelligence_r19 import number
from .actionability_r18 import target_action
from .pb_recommendation_r173 import supported

VARIANTS = {'V1 Only':(('V1',),False,False), 'V2 Only':(('V2',),False,False),
    'V1 + V2':(('V1','V2'),False,False), 'V1 + V2 + Cohort':(('V1','V2'),True,False),
    'Full Model':(('V1','V2'),True,True)}


def explain(predictions, quality, rhythm, agreement):
    result = dict(state=agreement['state'], models={})
    for name,p in predictions.items():
        q = quality.get(name,{})
        result['models'][name] = dict(algorithm='Core capacity + chart/precision constraints' if name=='V1' else 'V2 feature IQR neighbors, cross-chart ratio median',
            rawStable=p.get('stableScoreEstimate'), pbProxy=p.get('stablePBProxy'), rawPB=p.get('predictedPB'),
            calibratedPB=q.get('correctedPB'), calibrationBias=q.get('normalizedBias'),
            interval=q.get('interval'), localError=q.get('medianAbsoluteNormalizedError'),
            neighbors=p.get('pbNeighborCount'), neighborFamilies=p.get('neighborFamilies',[]),
            sixDimensionDemand=p.get('sixDimensionDemand'), capacity=p.get('capacity'),
            ceiling=p.get('scoreCeiling'), rhythmStatus=rhythm.get('perModel',{}).get(name,{}).get('status'),
            rhythmAdjustment=rhythm.get('perModel',{}).get(name,{}).get('normalizedAdjustment'),
            technicalPremise='PB observations do not measure repeated-attempt stability or causal weakness')
    return result


def select_targets(row, predictions, quality, rhythm, *, variant, ceiling, as_of):
    names, use_cohort, use_rhythm = VARIANTS[variant]
    models = {n:predictions[n] for n in names}; q = {n:quality[n] for n in names}
    fit = rhythm if use_rhythm else dict(status='Unknown',perModel={})
    reference = cohort_summary(row.get('cohort',{}) if use_cohort else {}, row['currentPB'])
    agreement = model_agreement(models,q)
    gate = confidence(models,q,agreement,fit,reference,ceiling)
    if number(ceiling) and row['currentPB']>ceiling:
        gate['level']='Insufficient'
        gate['components']['ScoreCeilingStatus']='actual_pb_above_20ips_reference'
        gate['reasons'].append('actual_pb_outside_model_scoring_reference')
    eligible = [n for n in names if models[n].get('status')=='available' and q[n].get('status') in ('strong','supported')]
    eligible.sort(key=lambda n:(q[n]['medianAbsoluteNormalizedError'], -len(models[n].get('neighborFamilies',[])), n))
    selected = eligible[0] if eligible else None
    targets = {}
    for kind in ('pb_challenge','stable'):
        reasons = []; target = None; source = 'V1' if kind=='stable' and 'V1' in eligible else selected if kind=='pb_challenge' else None
        if source:
            p = models[source]; residual = q[source]; adjustment = fit.get('perModel',{}).get(source,{}).get('normalizedAdjustment',0)
            if kind == 'stable':
                stable = p.get('stableScoreEstimate')
                if number(stable):
                    target = min(stable, int(stable+min(0,residual['normalizedBias']+adjustment)*ceiling)//100*100,
                                 residual['correctedPB'])
            else:
                target = int((residual['correctedPB']+adjustment*ceiling)//100*100)
                # A calibration cannot bypass the originating model's supported PB bound.
                target = min(target, p['predictedPB'])
                if agreement['state'] == 'Divergence': reasons.append('unresolved_model_divergence')
                if gate['level']=='Medium':
                    # Choose the selected model's lower empirical residual bound;
                    # this is error-based conservatism, never min(V1,V2).
                    target = min(target, int((residual['interval'][0]+adjustment*ceiling)//100*100))
        interval_limited = False
        if (kind=='stable' and target is not None and targets['pb_challenge']['executableTarget'] is not None
                and target > targets['pb_challenge']['executableTarget']):
            target = targets['pb_challenge']['executableTarget']; interval_limited = True
        if gate['level'] in ('Low','Insufficient'): reasons.append('confidence_'+gate['level'].lower())
        if target is None: reasons.append('stable_estimate_unsupported' if kind=='stable' else 'no_supported_personal_prediction')
        elif target <= row['currentPB']: reasons.append('no_positive_evidence_supported_gain')
        elif not number(ceiling) or not 0 < target <= ceiling: reasons.append('core_20ips_score_constraint')
        position = cohort_summary(row.get('cohort',{}) if use_cohort else {}, row['currentPB'],
            stable=target if kind=='stable' else None, challenge=target if kind=='pb_challenge' else None)
        cross_key = 'stable' if kind=='stable' else 'challenge'
        crossing = position['crossing'][cross_key]
        sufficient_crossing = (gate['level']=='High' and agreement['state']=='Agreement'
            and fit.get('status')=='Normal Performance' and all(q[n].get('status')=='strong' for n in names) and len(names)==2)
        proposed = target
        if crossing and not sufficient_crossing:
            # Try a conservative personal-error bound; never substitute Q25/Q50/Q75.
            alternative = int(q[source]['interval'][0]//100*100) if source and q[source].get('interval') else None
            if (alternative is not None and target is not None and alternative < target and alternative > row['currentPB']
                    and not cohort_summary(row['cohort'],row['currentPB'],stable=alternative)['crossing']['stable']):
                target = alternative
            else: reasons.append('cohort_q25_to_q75_crossing_unsupported')
        action = None; b4 = None
        if target is not None and not reasons:
            # B4 is unchanged. For a V2 target, independent ORIGINAL V1 stable/PB
            # evidence must also support the actual score. V2 proxy is never stable.
            b4_source = predictions.get('V1') if 'V1' in names else None
            if b4_source and b4_source.get('status')=='available':
                adapter = dict(row, prediction=b4_source)
                action = target_action(adapter,target,kind,as_of)
                b4 = action['actionability'] if action else None
            if not supported(action):
                reasons.append('original_b4_personal_stable_evidence_not_supported'); action = None
        targets[kind] = dict(rawTarget=proposed, executableTarget=target if action else None,
            chosenTarget=target, sourceModel=source, action=action, b4=b4, reasons=reasons,
            crossesQ25ToQ75=crossing, cohortReduced=target!=proposed, personalIntervalLimited=interval_limited,
            targetPosition=cohort_summary(row.get('cohort',{}),row['currentPB'],stable=target)['positions']['stable'],
            selectionRule='lowest independently audited local residual error; stable requires V1 semantics')
    if (targets['stable']['executableTarget'] is not None and targets['pb_challenge']['executableTarget'] is not None
            and targets['pb_challenge']['executableTarget']<=targets['stable']['executableTarget']):
        targets['pb_challenge'].update(executableTarget=None,action=None)
        targets['pb_challenge']['reasons'].append('no_distinct_challenge_above_stable_target')
    # Aggressive suppressed crossings are visible as Low, never a hidden Medium.
    if any('cohort_q25_to_q75_crossing_unsupported' in t['reasons'] for t in targets.values()) and not any(t['action'] for t in targets.values()):
        gate['level']='Low'; gate['reasons'].append('only_positive_targets_cross_cohort_without_support')
    return dict(confidence=gate['level'], evidence=gate, agreement=agreement, targets=targets,
        personalRhythm=fit, quality=q, cohort=cohort_summary(row.get('cohort',{}) if use_cohort else {},row['currentPB'],
            targets['stable']['executableTarget'],targets['pb_challenge']['executableTarget']),
        explanation=explain(models,q,fit,agreement))
