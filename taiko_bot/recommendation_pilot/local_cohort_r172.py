"""Read-free aggregation of normalized, current account PB snapshots.

The caller owns snapshot selection, account identity and official Core Rating.
Account identities remain in this in-memory index and never enter query output.
This is a conditional PB reference, not a next-play or attainment predictor.
"""
from collections import Counter, defaultdict
from math import fsum, isfinite
import re

from .rating_mapping_r14 import kernel_weight

VERSION = 'bot-r1.7.2-local-cohort/1'
QUANTILE_METHOD = 'inverse-weighted-empirical-CDF:first-cumulative-weight>=p*total'
_CHART = re.compile(r'song:[1-9][0-9]*:course:[1-5]\Z')


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def weighted_quantile(observations, probability):
    """Empirical quantile, no interpolation or fabricated observations.

    observations are (score, positive weight) pairs. Invalid values raise rather
    than silently changing the sample. All weights may be scaled together.
    """
    if not _number(probability) or probability > 1:
        raise ValueError('Invalid quantile probability')
    return _quantiles(observations, (probability,))[0]


def _quantiles(observations, probabilities=(.25, .5, .75)):
    pairs = sorted(observations)
    if not pairs:
        return [None] * len(probabilities)
    if any(not _number(v) or not _number(w) or w <= 0 for v, w in pairs):
        raise ValueError('Invalid weighted observation')
    total = fsum(w for _, w in pairs)
    result = []
    for probability in probabilities:
        threshold = probability * total
        cumulative = 0.0
        for value, weight in pairs:
            cumulative += weight
            if cumulative >= threshold:
                break
        result.append(value)
    return result


def _reference(pairs):
    total = fsum(w for _, w in pairs)
    ess = total * total / fsum(w*w for _, w in pairs) if pairs else 0.0
    q25, q50, q75 = _quantiles(pairs)
    return dict(playerCount=len(pairs), effectiveSampleSize=ess, q25=q25, q50=q50, q75=q75,
                grade='Limited' if len(pairs) >= 5 and ess >= 3 else 'Insufficient')


def _position(score, pairs, quartiles):
    if not _number(score) or not pairs:
        return dict(status='unavailable', band=None, percentile=None,
                    successProbability=None, reasonCodes=['score_or_distribution_missing'])
    q25, q50, q75 = quartiles
    band = ('below_q25' if score < q25 else 'above_q75' if score > q75 else
            'q25_to_q50' if score < q50 else 'q50_to_q75' if score > q50 else 'at_q50')
    total = fsum(w for _, w in pairs)
    return dict(status='available', score=score, band=band,
                empiricalShareBelow=fsum(w for s, w in pairs if s < score) / total,
                empiricalShareAtOrBelow=fsum(w for s, w in pairs if s <= score) / total,
                percentile=None, successProbability=None,
                interpretation='observed-PB-weight-share;not-personal-success-probability')


def _distribution(observations, eligible, *, pb, target, weighted):
    # Each tuple is score, weight, FC, DF, clear; one account contributes once.
    pairs = [(row[0], row[1]) for row in observations]
    scores = _reference(pairs)
    ess = scores['effectiveSampleSize']
    quartiles = [scores[name] for name in ('q25','q50','q75')]
    unweighted = _quantiles((s, 1) for s, _ in pairs) if weighted else quartiles
    n = len(pairs)
    crowns = {}
    for offset, name in ((2, 'FC'), (3, 'DF'), (4, 'Clear')):
        known = [row for row in observations if type(row[offset]) is bool]
        crowns[name] = dict(observedPlayerCount=len(known),
                           achievedPlayerCount=sum(row[offset] for row in known))
    return dict(status='available' if n else 'unavailable',
                grade=scores['grade'],
                rankingEligible=n >= 5 and ess >= 3,
                distinctPlayerCount=n, effectiveSampleSize=ess,
                eligiblePlayerCount=eligible, coverage=n/eligible if eligible else None,
                coverageDefinition='observed-chart-PB-accounts/eligible-accounts;owner-excluded',
                q25=quartiles[0], q50=quartiles[1], q75=quartiles[2],
                iqr=quartiles[2]-quartiles[0] if n else None,
                unweightedQuantiles=dict(zip(('q25', 'q50', 'q75'), unweighted)),
                weighted=weighted, quantileMethod=QUANTILE_METHOD,
                confidenceInterval=None, crowns=crowns,
                currentPosition=_position(pb, pairs, quartiles),
                targetPosition=_position(target, pairs, quartiles),
                personalSuccessProbability=None, nextPlayPrediction=None)


class LocalCohortIndex:
    """Consume a stream of distinct account snapshots, retaining compact rows.

    Each player supplies accountId, rating and charts (normalized dictionaries).
    Optional ratingExcludingChart maps chart IDs to official Core reratings.
    ratingExcludingChartDefault='unchanged' may only be supplied when the caller
    has checked that omitted charts do not change the official Core aggregate.
    Duplicate account entries are rejected: selecting a latest snapshot belongs
    to the reader. Identical chart duplicates collapse; conflicts isolate only
    that account/chart. Missing or zero PB is excluded, never imputed as a score.
    """
    def __init__(self, players):
        self._ratings = {}
        self._excluding = {}
        self._unchanged = set()
        self._charts = defaultdict(list)
        self._counts = Counter()
        self._coverage = []
        self._weight_cache = {}
        for player in players:
            account = player.get('accountId')
            if not isinstance(account, str) or not account:
                raise ValueError('Missing canonical account identity')
            if account in self._ratings:
                raise ValueError('Duplicate account snapshot')
            rating = player.get('rating')
            self._ratings[account] = rating if _number(rating) else None
            self._excluding[account] = dict(player.get('ratingExcludingChart') or {})
            default = player.get('ratingExcludingChartDefault')
            if default == 'unchanged' or (_number(default) and default == self._ratings[account]):
                self._unchanged.add(account)
            scores, conflicts = {}, set()
            for row in player.get('charts', ()):
                canonical = row.get('canonicalChartId')
                score = row.get('score')
                if not isinstance(canonical, str) or not _CHART.fullmatch(canonical):
                    self._counts['invalidIdentityRows'] += 1
                    continue
                if type(score) is not int or score <= 0:
                    self._counts['missingOrInvalidScoreRows'] += 1
                    continue
                values = (score, *(row.get(k) if type(row.get(k)) is bool else None
                                  for k in ('fullCombo', 'dondafulCombo', 'clear')))
                if canonical in scores:
                    if scores[canonical] != values:
                        conflicts.add(canonical)
                    else:
                        self._counts['identicalChartDuplicatesCollapsed'] += 1
                else:
                    scores[canonical] = values
            self._counts['conflictingAccountChartsExcluded'] += len(conflicts)
            for canonical in conflicts:
                scores.pop(canonical, None)
            self._coverage.append(len(scores))
            for canonical, values in scores.items():
                self._charts[canonical].append((account, *values))

    @property
    def chart_ids(self):
        return tuple(sorted(self._charts))

    def summary(self):
        sizes = [(n, 1) for n in self._coverage]
        return dict(version=VERSION, accountCount=len(self._ratings),
                    validRatingAccountCount=sum(v is not None for v in self._ratings.values()),
                    observedChartCount=len(self._charts),
                    accountChartCount=sum(self._coverage),
                    perAccountChartCoverage=dict(minimum=min(self._coverage, default=0),
                        q25=weighted_quantile(sizes, .25), q50=weighted_quantile(sizes, .5),
                        q75=weighted_quantile(sizes, .75), maximum=max(self._coverage, default=0)),
                    normalizationCounts=dict(self._counts))

    def _weights(self, owner_id, center, bandwidth):
        key = (owner_id, center, bandwidth)
        if key not in self._weight_cache:
            # Only the current query is cached, bounding memory for many owners.
            self._weight_cache.clear()
            self._weight_cache[key] = {
                account: kernel_weight(rating, center, bandwidth)
                for account, rating in self._ratings.items()
                if account != owner_id and rating is not None
                and abs(rating-center) < bandwidth}
        return self._weight_cache[key]

    def conditioned_scores(self, *, owner_id, rating_center, bandwidth=1.0):
        """Return only the weighted evidence used to compare a batch of candidates."""
        kernel_weight(rating_center, rating_center, bandwidth)
        weights = self._weights(owner_id, rating_center, bandwidth)
        return {cid: _reference([(score, weights[account]) for account, score, *_ in rows if account in weights])
                for cid, rows in self._charts.items()}

    def query(self, canonical_chart_id, *, owner_id, rating_center, pb=None,
              target=None, bandwidth=1.0, owner_rating_excluding_chart=None):
        if not isinstance(canonical_chart_id, str) or not _CHART.fullmatch(canonical_chart_id):
            raise ValueError('Invalid canonical chart identity')
        kernel_weight(rating_center, rating_center, bandwidth)  # Validate coordinates.
        rows = [row for row in self._charts.get(canonical_chart_id, ()) if row[0] != owner_id]
        weights = self._weights(owner_id, rating_center, bandwidth)
        overall = [(score, 1.0, fc, df, clear) for _, score, fc, df, clear in rows]
        matched = [(score, weights[account], fc, df, clear)
                   for account, score, fc, df, clear in rows if account in weights]
        result = dict(version=VERSION, canonicalChartId=canonical_chart_id,
            source='local-userdata-current-account-PB', dataKind='observed-anonymous-aggregate',
            ownerExcluded=True, ratingCenter=rating_center, bandwidth=bandwidth,
            kernel='compact-quadratic:1-(abs(r-center)/bandwidth)^2;exclusive-support',
            ratingDefinition='current-Bot-official-rating-current-constants-top20',
            targetChartInPrimaryRating='included-if-selected-by-current-official-Core',
            observationUnit='distinct-account-current-PB-snapshot;not-play-session',
            missingMeaning='unknown-excluded-not-zero-or-unplayed',
            overall=_distribution(overall, len(self._ratings)-(owner_id in self._ratings),
                                  pb=pb, target=target, weighted=False),
            conditioned=_distribution(matched, len(weights), pb=pb, target=target, weighted=True),
            leaveChartOutSensitivity=dict(status='unavailable',
                reasonCodes=['official-Core-chart-excluded-query-or-peer-ratings-missing']),
            limitations=['Local accounts are not all game players.',
                         'Cross-sectional PB and chart-inclusive Rating may be associated.',
                         'No confidence interval or individual attainment probability is estimated.',
                         'Local and Agent populations must not be pooled without account deduplication.'])
        if _number(owner_rating_excluding_chart):
            sensitivity_weights = {}
            covered = 0
            for account, rating in self._ratings.items():
                if account == owner_id:
                    continue
                excluded = self._excluding[account].get(canonical_chart_id,
                    rating if account in self._unchanged else None)
                if not _number(excluded):
                    continue
                covered += 1
                weight = kernel_weight(excluded, owner_rating_excluding_chart, bandwidth)
                if weight > 0:
                    sensitivity_weights[account] = weight
            observed = [(score, sensitivity_weights[account], fc, df, clear)
                        for account, score, fc, df, clear in rows if account in sensitivity_weights]
            result['leaveChartOutSensitivity'] = dict(
                status='available' if covered else 'unavailable',
                ratingCenter=owner_rating_excluding_chart,
                availablePeerRatingCount=covered,
                ratingDefinition='official-Core-aggregate-after-removing-queried-chart',
                distribution=_distribution(observed, len(sensitivity_weights),
                                           pb=pb, target=target, weighted=True))
        return result
