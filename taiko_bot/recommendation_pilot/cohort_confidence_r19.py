"""Cohort positions and empirical-residual evidence gates; no probabilities."""
from .intelligence_r19 import number
from .pb_recommendation_r173 import position


def cohort_summary(cohort, pb, stable=None, challenge=None):
    q = [cohort.get(k) for k in ('q25','q50','q75')]
    n = cohort.get('playerCount'); ess = cohort.get('effectiveSampleSize')
    valid = (all(number(v) for v in q) and q == sorted(q) and type(n) is int and n >= 5
             and number(ess) and 3 <= ess <= n+1e-8 and cohort.get('grade') != 'unavailable')
    strong = valid and ess >= 30  # Frozen R1.7.2 evidence policy, not a fitted personal rate.
    positions = {k: position(v, cohort) if valid else 'unknown'
                 for k,v in (('PB',pb),('stable',stable),('challenge',challenge))}
    crossings = {k: valid and number(pb) and number(v) and pb < q[0] and v > q[2]
                 for k,v in (('stable',stable),('challenge',challenge))}
    return dict(playerCount=n, ESS=ess, q25=q[0], q50=q[1], q75=q[2],
        IQR=q[2]-q[0] if valid else None, quality='strong' if strong else 'limited' if valid else 'unknown',
        positions=positions, crossing=crossings, personalSuccessProbability=None,
        policy='R1.7.2 frozen ESS evidence quality; quantiles never supply a personal target')


def model_agreement(predictions, quality):
    present = [name for name in ('V1','V2') if predictions.get(name,{}).get('status') == 'available'
               and quality.get(name,{}).get('interval')]
    if len(present) == 1: return dict(state=present[0]+' Only', overlap=None, reasons=['other_model_has_no_calibrated_interval'])
    if not present: return dict(state='Unresolved', overlap=None, reasons=['no_independently_calibrated_intervals'])
    a,b = (quality[n]['interval'] for n in ('V1','V2'))
    low,high = max(a[0],b[0]), min(a[1],b[1])
    return dict(state='Agreement' if low <= high else 'Divergence', overlap=[low,high] if low <= high else None,
        intervals={n:quality[n]['interval'] for n in ('V1','V2')},
        rawPBDifference=abs(predictions['V1']['predictedPB']-predictions['V2']['predictedPB']),
        calibratedPBDifference=abs(quality['V1']['correctedPB']-quality['V2']['correctedPB']),
        reasons=['compare independently calibrated empirical residual intervals; no score averaging'])


def confidence(predictions, quality, agreement, rhythm, cohort, ceiling):
    credible = [name for name,p in predictions.items() if p.get('status') == 'available'
                and quality.get(name,{}).get('status') in ('strong','supported')
                and (p.get('pbNeighborCount') or 0) >= 1 and p.get('provenance',{}).get('songFamilyExcluded') is True]
    reasons = []; level = 'Insufficient'
    negative = rhythm.get('status') in ('Systematic Underperformance','Systematic Overprediction')
    adjusted = negative and any(r.get('normalizedAdjustment',0) < 0 for r in rhythm.get('perModel',{}).values())
    unresolved_negative = any(r.get('status')=='Unknown' and r.get('train',{}).get('familyCount',0)>=2
        and number(r.get('train',{}).get('q75')) and r['train']['q75']<0
        and number(quality.get(name,{}).get('thresholdPolicy',{}).get('strongError'))
        and abs(r['train']['median'])>quality[name]['thresholdPolicy']['strongError']
        for name,r in rhythm.get('perModel',{}).items())
    if credible:
        level = 'Medium'
        if (len(credible) == 2 and agreement['state'] == 'Agreement'
                and all(quality[n]['status'] == 'strong' for n in credible) and not negative and not unresolved_negative):
            level = 'High'
    elif any(q.get('status') == 'poor' for q in quality.values()):
        level = 'Low'; reasons.append('out_of_sample_error_above_training_audit_q75')
    else: reasons.append('independent_personal_residual_support_insufficient')
    if negative and not adjusted and credible:
        level = 'Low'; reasons.append('replicated_negative_rhythm_residual_unresolved')
    elif adjusted:
        reasons.append('replicated_rhythm_overprediction_requires_downward_target_adjustment')
    if not number(ceiling) or ceiling <= 0:
        level = 'Insufficient'; reasons.append('modeled_score_ceiling_unknown')
    if agreement['state'] == 'Divergence': reasons.append('disjoint_error_intervals_stable_only')
    if unresolved_negative:reasons.append('multi_family_negative_rhythm_signal_not_replicated_no_high_grade')
    if rhythm.get('status') == 'Unknown': reasons.append('rhythm_unknown_no_specialist_support')
    return dict(level=level, reasons=reasons, components=dict(
        V1Evidence=dict(status=predictions.get('V1',{}).get('status'), residual=quality.get('V1',{}).get('status')),
        V2Evidence=dict(status=predictions.get('V2',{}).get('status'), residual=quality.get('V2',{}).get('status')),
        ModelAgreement=agreement['state'], GeneralResidualQuality={n:q.get('status') for n,q in quality.items()},
        RhythmCompatibility=rhythm.get('status','Unknown'), CohortQuality=cohort['quality'],
        ScoreCeilingStatus='known_20IPS' if number(ceiling) and ceiling > 0 else 'unknown'),
        personalSuccessProbability=None, calibratedErrorThresholds={n:q.get('thresholdPolicy') for n,q in quality.items()})
