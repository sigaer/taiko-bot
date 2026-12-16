"""Independent general residual calibration, with no rhythm prerequisite."""
from statistics import median
from .intelligence_r19 import (GENERAL_FEATURES, bucket, family_summary, metrics,
                               nearest, number, quantile, scales)
from .neighbor_index_r19 import NeighborIndex


def correction(target, training, scale, mode, *, index=None):
    if mode == 'identity':
        return 0.0
    if mode == 'global' or index is None:
        usable = [r for r in training if r['familyId'] != target['familyId'] and r.get('valid')]
    if mode == 'global':
        return family_summary(usable)['median']
    limit = int(mode.split('-')[1])
    neighbors = index.nearest(target, limit) if index is not None else nearest(target, usable, scale, limit)
    return median(r['normalizedResidual'] for _, r, _ in neighbors) if len(neighbors) >= 5 else None


def _global_biases(grouped):
    """Median of family medians, with and without each individual family."""
    medians = {family: median(items) for family, items in grouped.items()}
    ordered = sorted(medians, key=medians.get)
    values = [medians[f] for f in ordered]
    if len(values) < 2:
        return (values[0] if values else None), dict.fromkeys(ordered)
    # After deleting rank i, every remaining rank j >= i comes from j + 1.
    n = len(values) - 1
    middle = range((n - 1) // 2, n // 2 + 1)
    excluded = {family: median(values[j + 1 if j >= i else j] for j in middle)
                for i, family in enumerate(ordered)}
    return median(values), excluded


class ResidualCalibration:
    def __init__(self, observations):
        self.rows = []
        # Fit, select and audit sets are disjoint SONG FAMILIES inside the outer
        # training pool. All base predictions are inner grouped out-of-sample.
        self.fit, self.select, self.audit = [], [], []
        grouped = {}
        for row in observations:
            if not row.get('valid') or not number(row.get('normalizedResidual')):
                continue
            self.rows.append(row)
            family = row['familyId']
            role = bucket(family, 'r19-calibration-role', 5)
            if role < 3:
                self.fit.append(row)
                grouped.setdefault(family, []).append(row['normalizedResidual'])
            elif role == 3:
                self.select.append(row)
            else:
                self.audit.append(row)
        self.global_bias, self.excluding_family = _global_biases(grouped)
        self.scale = scales(self.fit, GENERAL_FEATURES)
        self.fit_index = NeighborIndex(self.fit, self.scale)
        errors = {mode: [] for mode in ('identity', 'global', 'local-12', 'local-24', 'local-48')}
        self.fit_index.prime(self.select, 48)
        for row in self.select:
            # Selection and fit families are disjoint. All local modes use the same ordering.
            neighbors = self.fit_index.nearest_rows(row, 48)
            residuals = [r['normalizedResidual'] for _, r in neighbors]
            biases = {'identity': 0.0, 'global': self.global_bias}
            if len(residuals) >= 5:
                for limit in (12, 24, 48):
                    biases[f'local-{limit}'] = median(residuals[:limit])
            for mode, bias in biases.items():
                if bias is not None:
                    errors[mode].append(dict(familyId=row['familyId'], absoluteError=abs(row['normalizedResidual']-bias)))
        self.selection = {mode: family_summary(items, 'absoluteError') for mode, items in errors.items()}
        eligible = [(v['median'], i, k) for i, (k, v) in enumerate(self.selection.items())
                    if v['familyCount'] >= 5 and v['median'] is not None]
        self.mode = min(eligible)[2] if eligible else 'identity'
        self.errors = []
        self.audited_rows = []
        self.residuals_by_chart = {}
        if self.mode.startswith('local-'):
            self.fit_index.prime(self.audit, int(self.mode.split('-')[1]))
        for row in self.audit:
            bias = self.bias(row)
            if bias is not None:
                adjusted = row['normalizedResidual'] - bias
                self.audited_rows.append((row, adjusted))
                self.residuals_by_chart.setdefault(row['canonicalChartId'], []).append(adjusted)
                self.errors.append(dict(row, adjustedResidual=adjusted, bias=bias, absoluteError=abs(adjusted)))
        absolute = [r['absoluteError'] for r in self.errors]
        self.thresholds = dict(strongError=quantile(absolute, .5), poorError=quantile(absolute, .75))
        # OOD boundary is learned from distances of genuinely separate audit families.
        distances = []
        self.error_index = NeighborIndex(self.errors, self.scale)
        self.error_index.prime(self.errors, 5)
        for row in self.errors:
            near = self.error_index.nearest_rows(row, 5)
            if len(near) >= 5:
                distances.append(near[4][0])
        self.radius = quantile(distances, .95)

    def bias(self, target):
        if self.mode == 'identity':
            return 0.0
        if self.mode == 'global':
            return self.excluding_family.get(target['familyId'], self.global_bias)
        near = self.fit_index.nearest_rows(target, int(self.mode.split('-')[1]))
        return median(r['normalizedResidual'] for _, r in near) if len(near) >= 5 else None

    def describe(self):
        return dict(selectedMode=self.mode, parameterSelection=self.selection,
            fittingFamilies=sorted({r['familyId'] for r in self.fit}),
            selectionFamilies=sorted({r['familyId'] for r in self.select}),
            auditFamilies=sorted({r['familyId'] for r in self.audit}),
            thresholds=self.thresholds, distanceRadius=self.radius,
            auditResidual=family_summary(self.errors, 'adjustedResidual'),
            source='inner grouped OOF only; no external validation/final holdout labels',
            notSuccessProbability=True)

    def apply(self, target, *, explain=True):
        if explain:
            near = self.error_index.nearest(target, 24)
        else:
            # R3 consumes the two identities for residuals, then discards matches.
            near = [(d, r, None) for d, r in self.error_index.nearest_rows(target, 24)]
        families = len(near)
        base = dict(status='unknown', familyCount=families, selectedMode=self.mode,
            correctedPB=None, interval=None, medianAbsoluteNormalizedError=None,
            calibratedStable=None, stableCalibration='PB residual can only conservatively reduce stable estimate',
            sourceFamilies=[r['familyId'] for _, r, _ in near], matches=[dict(
                canonicalChartId=r['canonicalChartId'], familyId=r['familyId'], distance=d,
                similarity=1/(1+d), majorDifferences=diff) for d, r, diff in near])
        # Quality remains available even if target lacks rhythm or an observed PB.
        if not number(target.get('predictedPB')) or not number(target.get('scoreCeiling')):
            base['reason'] = 'prediction_or_ceiling_missing'; return base
        if (len(self.excluding_family) < 5 or families < 5
                or self.radius is None or near[min(4, families-1)][0] > self.radius):
            base['reason'] = 'independent_residual_families_or_similarity_insufficient'; return base
        bias = self.bias(target)
        if bias is None:
            base['reason'] = 'calibration_fit_insufficient'; return base
        errors = [r['adjustedResidual'] for _, r, _ in near]
        absolute = median(abs(e) for e in errors)
        center = max(0, min(target['scoreCeiling'], int(target['predictedPB']+bias*target['scoreCeiling'])//100*100))
        low, high = quantile(errors, .1), quantile(errors, .9)
        interval = [max(0, min(target['scoreCeiling'], int(center+q*target['scoreCeiling'])//100*100)) for q in (low, high)]
        status = 'strong' if absolute <= self.thresholds['strongError'] else 'supported' if absolute <= self.thresholds['poorError'] else 'poor'
        base.update(status=status, correctedPB=center, interval=interval, normalizedBias=bias,
            empiricalErrorQ10=low, empiricalErrorQ90=high,
            medianAbsoluteNormalizedError=absolute, thresholdPolicy=self.thresholds,
            intervalMeaning='10–90% empirical residual interval; no claimed personal success probability',
            targetExcluded=True)
        return base


def summarize_bias(rows, rhythm):
    grouped = dict(difficulty={}, sixDimensions={}, rhythmStructure={}, neighborCount={})
    for row in rows:
        grouped['difficulty'].setdefault(f"course-{row['course']}/star-{row['star']}", []).append(row)
        count = row.get('neighborCount') or 0
        grouped['neighborCount'].setdefault('0' if not count else '1–5' if count < 6 else '6–11' if count < 12 else '12+', []).append(row)
        for group in rhythm.get(row['canonicalChartId'], {}).get('groups', ['unknown']):
            grouped['rhythmStructure'].setdefault(group, []).append(row)
    for key in ('big_song', 'stamina', 'speed', 'accuracy_power', 'rhythm', 'complex'):
        ordered = sorted((r for r in rows if number(r['features'].get(key))), key=lambda r: r['features'][key])
        grouped['sixDimensions'][key] = {label: metrics(ordered[len(ordered)*i//3:len(ordered)*(i+1)//3])
                                           for i, label in enumerate(('lower', 'middle', 'upper'))}
    for key in ('difficulty', 'neighborCount', 'rhythmStructure'):
        grouped[key] = {k: metrics(v) for k, v in grouped[key].items()}
    return grouped
