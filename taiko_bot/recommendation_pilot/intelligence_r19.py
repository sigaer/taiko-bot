"""Shared, JSON-native R1.9 math and deterministic family isolation contract."""
from hashlib import sha256
from math import ceil, isfinite, sqrt
from statistics import median

VERSION = 'bot-r1.9/1'
DIMENSIONS = ('big_song', 'stamina', 'speed', 'accuracy_power', 'rhythm', 'complex')
GENERAL_FEATURES = ('ceiling', 'density', 'bpm', 'difficulty', *DIMENSIONS)


def number(value):
    return type(value) in (int, float) and isfinite(value)


def quantile(values, q):
    values = sorted(v for v in values if number(v))
    return values[max(0, ceil(len(values)*q)-1)] if values else None


def bucket(family, salt, count):
    return int(sha256((salt+':'+family).encode()).hexdigest()[:12], 16) % count


def partition(family, reviewed=()):
    # Old review families cannot become independent validation labels.
    if family in reviewed:
        return 'train'
    value = bucket(family, 'r19-precommitted-family-split', 10)
    return 'holdout' if value < 2 else 'validation' if value < 4 else 'train'


def fold(family):
    return bucket(family, 'r19-outer-train', 3)


def context_for(family, reviewed=()):
    return 'train-'+str(fold(family)) if partition(family, reviewed) == 'train' else 'evaluation'


def allowed_family(family, context, reviewed=()):
    return (partition(family, reviewed) == 'train'
            and (context == 'evaluation' or context != 'train-'+str(fold(family))))


def family_summary(rows, key='normalizedResidual'):
    grouped = {}
    for row in rows:
        if number(row.get(key)):
            grouped.setdefault(row['familyId'], []).append(row[key])
    values = [v[0] if len(v) == 1 else median(v) for v in grouped.values()]
    ordered = sorted(v for v in values if number(v))
    low = ordered[ceil(len(ordered) * .25) - 1] if ordered else None
    high = ordered[ceil(len(ordered) * .75) - 1] if ordered else None
    return dict(sampleCount=len(rows), familyCount=len(values),
                median=median(values) if values else None,
                q25=low, q75=high, spread=(high-low) if values else None,
                negativeFraction=sum(v < 0 for v in values)/len(values) if values else None)


def scales(rows, names):
    result = {}
    for key in names:
        values = [r['features'][key] for r in rows if number(r.get('features', {}).get(key))]
        if len(values) < 3:
            continue
        width = quantile(values, .75)-quantile(values, .25)
        if width <= 0:
            width = max(values)-min(values)
        if width > 0:
            result[key] = width
    return result


def distance(left, right, scale):
    diffs = [(key, abs(left[key]-right[key])/width) for key, width in scale.items()
             if number(left.get(key)) and number(right.get(key))]
    if len(diffs) < max(2, len(scale)//2):
        return None, []
    return sqrt(sum(v*v for _, v in diffs)/len(diffs)), sorted(diffs, key=lambda x: -x[1])[:4]


def nearest(target, rows, scale, limit=24):
    found = []
    for row in rows:
        if row['familyId'] == target['familyId']:
            continue
        d, differences = distance(target['features'], row['features'], scale)
        if d is not None:
            found.append((d, row, differences))
    found.sort(key=lambda item: (item[0], item[1]['canonicalChartId']))
    chosen, seen = [], set()
    for item in found:
        if item[1]['familyId'] not in seen:
            chosen.append(item); seen.add(item[1]['familyId'])
        if len(chosen) >= limit:
            break
    return chosen


def metrics(rows, prediction_key='predictedPB'):
    valid = [r for r in rows if number(r.get(prediction_key)) and number(r.get('actualPB'))
             and number(r.get('scoreCeiling')) and 0 < r['actualPB'] <= r['scoreCeiling']]
    residuals = [r['actualPB']-r[prediction_key] for r in valid]
    normalized = [v/r['scoreCeiling'] for v, r in zip(residuals, valid)]
    return dict(count=len(valid), families=len({r['familyId'] for r in valid}),
        MAE=sum(abs(v) for v in residuals)/len(valid) if valid else None,
        medianAbsoluteError=median(map(abs, residuals)) if valid else None,
        medianSignedResidual=median(residuals) if valid else None,
        normalizedMAE=sum(abs(v) for v in normalized)/len(valid) if valid else None,
        normalizedMedianAbsoluteError=median(map(abs, normalized)) if valid else None,
        residualDistribution={str(q): quantile(residuals, q) for q in (.05, .25, .5, .75, .95)},
        normalizedResidualDistribution={str(q): quantile(normalized, q) for q in (.05, .25, .5, .75, .95)})
