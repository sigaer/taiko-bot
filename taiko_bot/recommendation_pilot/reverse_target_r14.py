"""Bounded inversion of conditional score quantiles, never achiever statistics."""
from math import isfinite


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def reverse_target(target_score, cells, *, canonical_chart_id, max_rating_gap=1.0):
    """Interpolate roots on an observed Rating grid; do not fit a PB predictor.

    A root of conditional median score is NOT median Rating among achievers.
    The supplied cells must already pass identity/revision/rating query checks.
    One center, an unbracketed target, duplicate centers or nonmonotone grids
    cannot identify even this descriptive inverse. No extrapolation is done.
    """
    result = dict(status='unavailable', targetScore=target_score,
        estimatedRatingMedian=None, estimatedRatingInterval=None,
        supportingChartCoverage=0.0, supportingCenters=0,
        estimand='rating_at_conditional_score_quantile_crossing',
        actualAchieverRatingDistribution=None,
        uncertainty=dict(confidenceInterval=None, calibrated=False,
            interpretation='quantile-crossing-span-not-a-statistical-confidence-interval'),
        reasonCodes=[])
    if not _number(target_score) or target_score <= 0 or not _number(max_rating_gap) or max_rating_gap <= 0:
        result['reasonCodes']=['INVALID_REVERSE_QUERY']; return result
    cells=list(cells)
    usable=[]
    revisions=set()
    for cell in cells:
        if not isinstance(cell,dict) or cell.get('status')!='available': continue
        d=cell.get('distribution') or {}
        if d.get('canonicalChartId')!=canonical_chart_id or not cell.get('allowedUses',{}).get('ranking'): continue
        values=[d.get(k) for k in ('ratingCenter','q25','q50','q75')]
        if not all(_number(v) for v in values) or values[1:]!=sorted(values[1:]): continue
        # Distinct centers may have different snapshot hashes, but must describe
        # one chart revision and compatible observation/Rating definitions.
        if any(not d.get(k) for k in ('chartRevision','ratingDefinition','observationWindow','scoreUnit','sourceManifest')):
            continue
        revision=tuple(d.get(k) for k in ('chartRevision','ratingDefinition','observationWindow','scoreUnit','sourceManifest'))
        revision=repr(revision)
        revisions.add(revision);usable.append(values)
    result['supportingChartCoverage']=len(usable)/len(cells) if cells else 0.0
    result['supportingCenters']=len({r[0] for r in usable})
    if len(usable)<2:
        result['reasonCodes']=['MULTIPLE_RATING_CENTERS_REQUIRED'];return result
    usable.sort()
    if len(revisions)!=1 or len({r[0] for r in usable})!=len(usable):
        result['reasonCodes']=['INCOMPATIBLE_OR_DUPLICATE_RATING_GRID'];return result
    if any(a[i]>b[i] for a,b in zip(usable,usable[1:]) for i in (1,2,3)):
        result['reasonCodes']=['NONMONOTONE_CONDITIONAL_GRID'];return result
    def root(column):
        points=[r[0] for r in usable if r[column]==target_score]
        if len(points)>1: return None  # Flat score plateau is not a unique root.
        if points: return points[0]
        for a,b in zip(usable,usable[1:]):
            if a[column]<target_score<b[column] and b[0]-a[0]<=max_rating_gap:
                return a[0]+(b[0]-a[0])*(target_score-a[column])/(b[column]-a[column])
        return None
    median,low,high=root(2),root(3),root(1)
    if median is None:
        result['reasonCodes']=['TARGET_NOT_UNIQUELY_BRACKETED_WITHIN_BOUND'];return result
    result.update(status='estimated',estimatedRatingMedian=median,
        estimatedRatingInterval=[low,high] if low is not None and high is not None else None,
        reasonCodes=['BOUNDED_CONDITIONAL_QUANTILE_INTERPOLATION_NOT_ACHIEVER_STATISTICS'])
    result['uncertainty'].update(maxRatingGap=max_rating_gap,
        intervalBracketed=low is not None and high is not None)
    return result
