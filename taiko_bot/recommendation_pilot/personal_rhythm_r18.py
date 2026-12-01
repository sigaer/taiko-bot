"""Matched residual diagnostics with song-family holdout; no new PB predictor."""
from collections import Counter
from hashlib import sha256
from statistics import median
from .cross_validation_r18 import number

GROUPS=('ordinary_16','continuous_12','continuous_24','mixed_12_24')
CONTROL_FIELDS=('density','bpm','stamina','speed','complex')


def split_family(family):
    return 'holdout' if int(sha256(('r18-fixed-split:'+family).encode()).hexdigest()[:8],16)%4==0 else 'train'


def usable(row):
    return (row.get('rhythm',{}).get('status')=='available'
        and number(row.get('actualPB')) and number(row.get('predictedPB'))
        and number(row.get('scoreCeiling')) and row['scoreCeiling']>0
        and 0<row['actualPB']<=row['scoreCeiling'] and 0<row['predictedPB']<=row['scoreCeiling']
        and row.get('targetIdentityExcluded') is True and row.get('familyId')
        and number(row.get('neighborCount')) and row['neighborCount']>=1
        and all(number(row.get('controls',{}).get(k)) for k in CONTROL_FIELDS))


def comparable(left,right):
    # Owner policy: course and official stars do not restrict residual controls.
    if left['familyId']==right['familyId']: return False
    if abs(left['scoreCeiling']/right['scoreCeiling']-1)>.10:return False
    if (left['neighborCount']>=6)!=(right['neighborCount']>=6):return False
    return all(abs(left['controls'][k]-right['controls'][k])<=.25*max(abs(left['controls'][k]),abs(right['controls'][k]),1)
               for k in CONTROL_FIELDS)


def residual(row):
    return (row['actualPB']-row['predictedPB'])/row['scoreCeiling']


def build_profile(rows, *, exclude_family=None, min_families=5):
    """Controls: unrestricted star/course, ceiling ±10%, neighbor tier, features ±25%.

    Median within-family diagnostic avoids duplicate versions creating support.
    Thresholds are explicit uncalibrated review policies. No score correction is
    learned/applied; holdout is a separate association test, not future plays.
    """
    eligible=[r for r in rows if usable(r) and r['familyId']!=exclude_family]
    train=[r for r in eligible if split_family(r['familyId'])=='train']
    test=[r for r in eligible if split_family(r['familyId'])=='holdout']
    result={}
    for group in GROUPS:
        def raw_summary(source):
            observed=[r for r in source if group in r['rhythm']['groups']]
            residuals=[r['actualPB']-r['predictedPB'] for r in observed]
            return dict(chartCount=len(observed),familyCount=len({r['familyId'] for r in observed}),
                medianResidual=median(residuals) if residuals else None,
                meanAbsoluteResidual=sum(abs(v) for v in residuals)/len(residuals) if residuals else None,
                interpretation='Unadjusted description; not evidence of rhythm-specific weakness')
        def observations(source):
            values=[]
            for row in source:
                if group not in row['rhythm']['groups']:continue
                controls=[c for c in train if group not in c['rhythm']['groups'] and comparable(row,c)]
                families={}
                for c in controls:families.setdefault(c['familyId'],[]).append(residual(c))
                if len(families)<3:continue
                baseline=median(median(v) for v in families.values())
                values.append(dict(canonicalChartId=row['canonicalChartId'],familyId=row['familyId'],
                    residual=row['actualPB']-row['predictedPB'],normalizedResidual=residual(row),
                    matchedControlResidual=baseline,adjustedResidual=residual(row)-baseline,
                    matchedControlFamilies=sorted(families)))
            return values
        observed,heldout=observations(train),observations(test)
        def aggregate(items):
            families={}
            for r in items:families.setdefault(r['familyId'],[]).append(r['adjustedResidual'])
            values=[median(v) for v in families.values()]
            return dict(familyCount=len(values),medianAdjustedResidual=median(values) if values else None,
                negativeFraction=sum(v<0 for v in values)/len(values) if values else None)
        a,b=aggregate(observed),aggregate(heldout)
        status='unknown';reason='insufficient_matched_independent_families'
        if a['familyCount']>=min_families and b['familyCount']>=3:
            if a['medianAdjustedResidual']<-.01 and a['negativeFraction']>=.75 and b['medianAdjustedResidual']<-.01 and b['negativeFraction']>=.75:
                status='systematic_negative_residual';reason='negative_association_replicated_on_holdout'
            elif abs(a['medianAdjustedResidual'])<=.01 and abs(b['medianAdjustedResidual'])<=.01:
                status='compatible';reason='no_large_matched_residual_in_both_splits'
            else:reason='train_holdout_inconsistent_or_uncertain'
        result[group]=dict(status=status,reason=reason,train=a,holdout=b,
            trainObservations=observed,holdoutObservations=heldout,
            rawTrain=raw_summary(train),rawHoldout=raw_summary(test))
    return dict(version='bot-r1.8-personal-rhythm/2',groups=result,excludedFamily=exclude_family,
        counts=dict(input=len(rows),usable=len(eligible),train=len(train),holdout=len(test)),
        split='sha256(song-family), 75/25; holdout labels never calibrate train controls',
        controls=dict(sameCourseAndStar=False,ceilingTolerance=.10,majorFeatureTolerance=.25,
            neighborTier=6,minControlFamilies=3,minTrainFamilies=min_families,minHoldoutFamilies=3),
        limitations=['Cross-sectional PB residual association, not a causal weakness or attempt success probability.',
            'Existing base models are frozen; this diagnoses independent chart holdout, not temporal generalization.',
            'No learned correction or validated improvement claimed.'])


def personal_fit(rhythm, profile):
    if rhythm.get('status')!='available' or not rhythm.get('groups'):return dict(status='unknown',groups={},reason='rhythm_structure_missing')
    groups={k:profile['groups'][k] for k in rhythm['groups'] if k in profile['groups']}
    states=[v['status'] for v in groups.values()]
    state='mismatch' if 'systematic_negative_residual' in states else 'compatible' if states and all(v=='compatible' for v in states) else 'unknown'
    return dict(status=state,groups={k:{field:v[field] for field in ('status','reason','train','holdout')} for k,v in groups.items()},
        excludedFamily=profile['excludedFamily'],notCausalWeakness=True)
