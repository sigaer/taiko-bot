"""Evidence-gated score targets. Cohort references never generate scores."""
from copy import deepcopy
from .cross_validation_r18 import number
from .pb_recommendation_r173 import position, supported
from .actionability_r18 import target_action

VARIANTS = {
    'V1 Only': (('V1',),False,False), 'V2 Only': (('V2',),False,False),
    'V1 + V2': (('V1','V2'),False,False),
    'V1 + Cohort': (('V1',),True,False), 'V2 + Cohort': (('V2',),True,False),
    'V1 + V2 + Cohort': (('V1','V2'),True,False),
    'Full Model': (('V1','V2'),True,True),
}


def select_targets(row, comparison, *, variant, rhythm, fit, quality, as_of):
    names,use_cohort,use_rhythm=VARIANTS[variant]
    models=[comparison['models'][n] for n in names if comparison['models'][n]['status']=='available']
    reasons=[];confidence='Low';cohort=row.get('cohort',{})
    valid_q=all(number(cohort.get(k)) for k in ('q25','q50','q75')) and cohort['q25']<=cohort['q50']<=cohort['q75']
    reference=(valid_q and type(cohort.get('playerCount')) is int and cohort['playerCount']>=5
        and number(cohort.get('effectiveSampleSize')) and 3<=cohort['effectiveSampleSize']<=cohort['playerCount']
        and cohort.get('grade')!='unavailable')
    strong_reference=reference and cohort['effectiveSampleSize']>=30
    def enough(m, high=False):
        return (number(m.get('reliability')) and m['reliability']>=(.8 if high else .6)
            and all(type(m.get(k)) is int and m[k]>=(6 if high else 1) for k in ('stableNeighborCount','pbNeighborCount'))
            and m['modelSpecificEvidence'].get('provenance',{}).get('targetExcludedFromCapacityAndNeighbors') is True)
    credible=[m for m in models if enough(m)]
    individual_quality={m['model']:quality.get(m['model'],{'status':'unknown'}) for m in models}
    if credible:confidence='Medium'
    else:reasons.append('individual_prediction_quality_insufficient')
    dual=(len(models)==2 and comparison['state']=='both_agree'
        and all(comparison['differences'].get(k,{}).get('withinPolicy') is True for k in ('stableScoreEstimate','predictedPB'))
        and comparison['models']['V1'].get('independentAlgorithm')
        and comparison['models']['V2'].get('independentAlgorithm')
        and comparison['models']['V1']['independentAlgorithm']!=comparison['models']['V2']['independentAlgorithm'])
    if (dual and all(enough(m,True) for m in models) and all(q.get('status')=='supported' for q in individual_quality.values())
            and (not use_cohort or strong_reference) and (not use_rhythm or fit.get('status')=='compatible')):
        confidence='High'
    if len(models)<len(names):reasons.append('requested_model_missing_keep_other_coverage')
    if comparison['state']=='both_disagree' and len(names)==2:
        reasons.append('models_disagree_conservative_stable_only')
    if any(q.get('status')=='poor' for q in individual_quality.values()):confidence='Low';reasons.append('historical_residual_quality_poor')
    elif not individual_quality or any(q.get('status')!='supported' for q in individual_quality.values()):reasons.append('historical_residual_quality_unknown')
    if use_cohort and not reference:reasons.append('cohort_reference_insufficient')
    if use_rhythm and fit.get('status')=='mismatch':confidence='Low';reasons.append('replicated_rhythm_residual_mismatch')
    elif use_rhythm and fit.get('status')!='compatible':reasons.append('personal_rhythm_fit_unknown')
    decisions={}
    for field,kind in (('stableScoreEstimate','stable'),('predictedPB','pb_challenge')):
        eligible=[m for m in credible if type(m.get(field)) is int]
        chosen=min(eligible,key=lambda m:(m[field],m['model'])) if eligible else None
        target=chosen[field] if chosen else None
        blocked=[]
        if confidence=='Low':blocked.append('low_confidence_no_executable_number')
        if kind=='pb_challenge' and confidence!='High':blocked.append('challenge_requires_high_confidence')
        if target is None:blocked.append('model_estimate_missing')
        elif type(row.get('currentPB')) is not int or target<=row['currentPB']:blocked.append('no_positive_gain')
        ceilings=[min(m['scoreCeiling'],m.get('referenceScoreCeiling',m['scoreCeiling'])) for m in models
                  if type(m.get('scoreCeiling')) is int and type(m.get('referenceScoreCeiling',m['scoreCeiling'])) is int]
        if any(m.get('referenceScoreCeiling',m.get('scoreCeiling')) is None for m in models):
            blocked.append('reference_ceiling_unknown')
        if target is not None and (not ceilings or target>min(ceilings)):blocked.append('modeled_ceiling_exceeded_or_unknown')
        leap=(use_cohort and reference and type(row.get('currentPB')) is int and row['currentPB']<cohort['q25']
            and target is not None and target>cohort['q75'])
        if leap and not (confidence=='High' and dual and rhythm.get('status')=='available' and fit.get('status')=='compatible'):
            blocked.append('q25_to_above_q75_requires_independent_personal_and_technical_evidence')
        action=None
        if target is not None and not blocked:
            # Use the selected model's ORIGINAL evidence. Never relabel V2 as
            # Core to evade B4's registered-model requirement.
            adapter=deepcopy(row);adapter['prediction']=chosen['modelSpecificEvidence']
            action=target_action(adapter,target,kind,as_of)
            if not supported(action):blocked.append('original_b4_not_supported')
        decisions[kind]=dict(rawTarget=target,sourceModel=chosen['model'] if chosen else None,
            executableTarget=target if action and not blocked else None,
            action=action if not blocked else None,reasons=blocked,
            targetPosition=position(target,cohort),crossesQ25ToQ75=leap)
    return dict(variant=variant,confidence=confidence,reasonCodes=reasons,targets=decisions,
        modelState=comparison['state'],personalFit=fit if use_rhythm else None,quality=quality,
        cohortUsed=use_cohort,rhythmUsed=use_rhythm,successProbability=None,
        policy='lexicographic-gates/1; experimental thresholds, no validated weights or success percentages')
