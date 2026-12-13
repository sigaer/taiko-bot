"""Marginal Rating optimization without chart quotas. Probability is conditional on play."""
from collections import Counter

from taiko_bot.overall_rating_recommendation import GAIN_EPSILON


def risk(pred):
    # Only evidence quality here. Goal difficulty is already in the calibrated p.
    return {'high': 0., 'medium': .06, 'low': .18}[pred['confidence']]


def choices(row, feedback):
    prediction = row['prediction']
    uncertainty = risk(prediction)
    for item in row['targets']:
        gain, p = item['rating']['gain'], item['probability']
        item['expected'] = None if p is None else p * gain
        item['risk'] = uncertainty * gain
        item['utility'] = None if p is None else item['expected'] - item['risk']
        if gain <= GAIN_EPSILON or feedback.get('choice') == 'REJECT':
            continue
        # Keep unsupported targets in the audit. Unknown probabilities cannot
        # compete on expected value. A nearby, personally supported PB can
        # still be shown as a secondary practice suggestion.
        if p is None:
            if row['mode'] == 'new' or item['margin'] < 0:
                continue
        elif p < (.50 if row['mode'] == 'new' else .30):
            continue
        # A high score ceiling is not personal evidence. Reserve ambitious
        # scenarios for the optional stretch, allowing for judgement rounding.
        if item['margin'] < (-1000 if prediction['confidence'] == 'low' else -5000):
            continue
        adjusted = feedback.get('adjusted')
        if adjusted and item['score'] > adjusted:
            continue
        yield item


def optimize(session, candidates, limit, feedback):
    if not 1 <= limit <= 50:
        raise ValueError('invalid recommendation count')
    pool = []
    for row in candidates:
        pref = feedback.get(row['family'], {})
        options = list(choices(row, pref))
        if options:
            pool.append((row, options, pref))
    selected, result = [], []
    axes, courses = Counter(), Counter()
    while pool and len(result) < limit:
        best = None
        for index, (row, options, pref) in enumerate(pool):
            pred = row['prediction']
            diversity = 1 + .025 * axes[pred['axis']] + .01 * courses[row['key'][1]]
            preference = (1.05 if pref.get('choice') == 'ACCEPT' else 1.) / (1 + .15 * pref.get('recent', 0))
            for item in options:
                delta = (session.rating.simulate(row['key'], item['scenario'], selected)
                         if selected else item['rating'])
                if delta['gain'] <= GAIN_EPSILON:
                    continue
                p = item['probability']
                value = delta['gain'] * ((p - risk(pred)) if p is not None else 1.)
                order = (p is not None, value * preference / diversity, -item['score'], -index)
                if best is None or order > best[0]:
                    best = order, index, item, delta
        if best is None:
            break
        order, index, main, delta = best
        row, _, _ = pool.pop(index)
        selected.append((row['key'], main['scenario']))
        axes[row['prediction']['axis']] += 1
        courses[row['key'][1]] += 1
        valid = [t for t in row['targets'] if t['rating']['gain'] > GAIN_EPSILON and t['probability'] is not None]
        lower = [t for t in valid if t['score'] < main['score'] and t['probability'] >= .5]
        higher = [t for t in valid if t['score'] > main['score'] and t['probability'] >= .25]
        result.append(dict(row, main=main, stable=lower[-1] if lower else None,
                           stretch=higher[0] if higher else None, marginal=delta,
                           rankUtility=order[1] if order[0] else None))
    return result
