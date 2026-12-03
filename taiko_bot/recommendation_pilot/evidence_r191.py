"""Final acceptance evidence semantics; no score fitting or technical mastery claims."""
from fractions import Fraction
from .intelligence_r19 import number, quantile


def independent_support(predictions, quality):
    """Expose the independent evidence that can justify High, model by model."""
    result = {}
    for name in ('V1', 'V2'):
        p, q = predictions.get(name, {}), quality.get(name, {})
        families = set(p.get('neighborFamilies', []))
        residual_families = set(q.get('sourceFamilies', []))
        target = p.get('familyId')
        valid = (p.get('status') == 'available' and q.get('status') in ('strong', 'supported')
                 and p.get('provenance', {}).get('songFamilyExcluded') is True
                 and q.get('targetExcluded') is True and target is not None
                 and len(families) >= 1 and len(residual_families) >= 5
                 and target not in families | residual_families
                 and number(q.get('medianAbsoluteNormalizedError')) and bool(q.get('interval')))
        result[name] = dict(valid=valid, strong=valid and q['status'] == 'strong',
            predictionFamilies=len(families), residualFamilies=len(residual_families),
            targetFamilyExcluded=target is not None and target not in families | residual_families,
            medianAbsoluteNormalizedError=q.get('medianAbsoluteNormalizedError'))
    return result


def negative_signals(fit, quality):
    """R1.9's existing warning now has target consequences, even before replication.

    Two or more independent fit families with an entirely negative upper quartile
    and median beyond the learned strong-error threshold cannot justify a stable
    target. Unknown is preserved: this is unresolved prediction risk, not a claim
    of weakness. A single family or missing structure alone is not a veto.
    """
    result = {}
    for name, item in fit.get('perModel', {}).items():
        train = item.get('train', {})
        threshold = quality.get(name, {}).get('thresholdPolicy', {}).get('strongError')
        if (item.get('status') == 'Unknown' and train.get('familyCount', 0) >= 2
                and number(train.get('q75')) and train['q75'] < 0
                and number(train.get('median')) and number(threshold)
                and -train['median'] > threshold):
            result[name] = dict(trainFamilies=train['familyCount'], trainMedian=train['median'],
                trainQ75=train['q75'], learnedErrorThreshold=threshold,
                auditFamilies=item.get('audit', {}).get('familyCount', 0),
                auditMedian=item.get('audit', {}).get('median'),
                interpretation='unresolved multi-family model overprediction; no causal weakness claim')
    return result


def replicated_neutral(fit):
    """Normal Performance means no replicated residual bias, never mastery."""
    per_model = fit.get('perModel', {})
    return (fit.get('status') == 'Normal Performance' and all(
        per_model.get(n, {}).get('status') == 'Normal Performance'
        and per_model[n].get('train', {}).get('familyCount', 0) >= 5
        and per_model[n].get('audit', {}).get('familyCount', 0) >= 5
        and per_model[n].get('normalizedAdjustment', 0) == 0
        for n in ('V1', 'V2')))


def structure_limits(training_structures):
    """Public feature envelopes from permitted fit families only; no PB labels."""
    fields = ('maxBPM', 'localDensity', 'run16')
    return dict(familyCount=len(training_structures),
        upperQuartiles={k: quantile([r.get(k) for r in training_structures], .75) for k in fields},
        learnedFrom='R1.9 permitted fit families; public structure only',
        interpretation='screen for non-extreme speed/run demand, not technical mastery')


def simple_structure(structure, max_bpm, limits):
    f = structure.get('features', {})
    raw = structure.get('exactSubdivisionCounts', {})
    rapid = {k: v for k, v in raw.items() if Fraction(k) >= 8}
    total = sum(rapid.values())
    common = rapid.get('8', 0) + rapid.get('16', 0)
    checks = dict(realCompleteStructure=structure.get('eligibleForProfile') is True,
        eighthSixteenthMajority=total > 0 and common > total / 2,
        noFasterThanTwentyFourth=not any(Fraction(k) > 24 and v > 0 for k, v in rapid.items()),
        noRepeatedIrregularRapidSubdivision=not any(k not in ('8', '12', '16', '24') and v >= 2 for k, v in rapid.items()),
        noTwelveTwentyFourSwitch=f.get('transition12To24') == f.get('transition24To12') == 0,
        noDenseTwentyFourthRun=number(f.get('run24')) and f['run24'] <= 2,
        referenceFamilies=limits.get('familyCount', 0) >= 5)
    values = dict(maxBPM=max_bpm, localDensity=f.get('localDensity'), run16=f.get('run16'))
    bounds = limits.get('upperQuartiles', {})
    bpm_bound = bounds.get('maxBPM')
    checks['maxBPMWithinFitEnvelope'] = number(max_bpm) and number(bpm_bound) and max_bpm <= bpm_bound
    # A short burst and a long sustained run are different demands. Compare their
    # joint scaled load, instead of making one slightly high density a hard veto.
    load = [values[k]/bounds[k] for k in ('localDensity', 'run16')
            if number(values[k]) and number(bounds.get(k)) and bounds[k] > 0]
    joint_load = sum(v*v for v in load)/2 if len(load) == 2 else None
    checks['jointDensityRunWithinFitEnvelope'] = joint_load is not None and joint_load <= 1
    return dict(eligible=all(checks.values()), checks=checks, values=values,
        bounds=bounds, jointSquaredLoad=joint_load, commonRapidFraction=common/total if total else None,
        policy='majority 8/16; no faster/repeated irregular subdivisions, 12↔24 switches or 24th chain; fit-family Q75 BPM and joint density/run envelope',
        masteryEstablished=False)
