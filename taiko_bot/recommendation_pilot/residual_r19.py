"""Independent general residual calibration, with no rhythm prerequisite."""
from statistics import median
from .intelligence_r19 import (GENERAL_FEATURES, bucket, family_summary, metrics,
                               nearest, number, quantile, scales)
from .neighbor_index_r19 import NeighborIndex


def correction(target, training, scale, mode, *, index=None):
    usable = [r for r in training if r['familyId'] != target['familyId'] and r.get('valid')]
    if mode == 'identity':
        return 0.0
    if mode == 'global':
        return family_summary(usable)['median']
    limit = int(mode.split('-')[1])
    neighbors = index.nearest(target, limit) if index is not None else nearest(target, usable, scale, limit)
    return median(r['normalizedResidual'] for _, r, _ in neighbors) if len(neighbors) >= 5 else None


class ResidualCalibration:
    def __init__(self, observations):
        self.rows = [r for r in observations if r.get('valid') and number(r.get('normalizedResidual'))]
        # Fit, select and audit sets are disjoint SONG FAMILIES inside the outer
        # training pool. All base predictions are inner grouped out-of-sample.
        self.fit = [r for r in self.rows if bucket(r['familyId'], 'r19-calibration-role', 5) < 3]
        self.select = [r for r in self.rows if bucket(r['familyId'], 'r19-calibration-role', 5) == 3]
        self.audit = [r for r in self.rows if bucket(r['familyId'], 'r19-calibration-role', 5) == 4]
        self.scale = scales(self.fit, GENERAL_FEATURES)
        self.fit_index = NeighborIndex(self.fit, self.scale)
        self.selection = {}
        for mode in ('identity', 'global', 'local-12', 'local-24', 'local-48'):
            errors = []
            for row in self.select:
                bias = correction(row, self.fit, self.scale, mode, index=self.fit_index)
                if bias is not None:
                    errors.append(dict(row, absoluteError=abs(row['normalizedResidual']-bias)))
            summary = family_summary(errors, 'absoluteError')
            self.selection[mode] = summary
        eligible = [(v['median'], i, k) for i, (k, v) in enumerate(self.selection.items())
                    if v['familyCount'] >= 5 and v['median'] is not None]
        self.mode = min(eligible)[2] if eligible else 'identity'
        self.errors = []
        for row in self.audit:
            bias = correction(row, self.fit, self.scale, self.mode, index=self.fit_index)
            if bias is not None:
                self.errors.append(dict(row, adjustedResidual=row['normalizedResidual']-bias,
                                        bias=bias, absoluteError=abs(row['normalizedResidual']-bias)))
        absolute = [r['absoluteError'] for r in self.errors]
        self.thresholds = dict(strongError=quantile(absolute, .5), poorError=quantile(absolute, .75))
        # OOD boundary is learned from distances of genuinely separate audit families.
        distances = []
        self.error_index = NeighborIndex(self.errors, self.scale)
        for row in self.errors:
            near = self.error_index.nearest(row, 12)
            if len(near) >= 5:
                distances.append(near[min(4, len(near)-1)][0])
        self.radius = quantile(distances, .95)

    def describe(self):
        return dict(selectedMode=self.mode, parameterSelection=self.selection,
            fittingFamilies=sorted({r['familyId'] for r in self.fit}),
            selectionFamilies=sorted({r['familyId'] for r in self.select}),
            auditFamilies=sorted({r['familyId'] for r in self.audit}),
            thresholds=self.thresholds, distanceRadius=self.radius,
            auditResidual=family_summary(self.errors, 'adjustedResidual'),
            source='inner grouped OOF only; no external validation/final holdout labels',
            notSuccessProbability=True)

    def apply(self, target):
        near = self.error_index.nearest(target, 24)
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
        if (len({r['familyId'] for r in self.fit}) < 5 or families < 5
                or self.radius is None or near[min(4, families-1)][0] > self.radius):
            base['reason'] = 'independent_residual_families_or_similarity_insufficient'; return base
        bias = correction(target, self.fit, self.scale, self.mode, index=self.fit_index)
        if bias is None:
            base['reason'] = 'calibration_fit_insufficient'; return base
        errors = [r['adjustedResidual'] for _, r, _ in near]
        absolute = median(abs(e) for e in errors)
        center = max(0, min(target['scoreCeiling'], int(target['predictedPB']+bias*target['scoreCeiling'])//100*100))
        interval = [max(0, min(target['scoreCeiling'], int(center+quantile(errors, q)*target['scoreCeiling'])//100*100)) for q in (.1, .9)]
        status = 'strong' if absolute <= self.thresholds['strongError'] else 'supported' if absolute <= self.thresholds['poorError'] else 'poor'
        base.update(status=status, correctedPB=center, interval=interval, normalizedBias=bias,
            empiricalErrorQ10=quantile(errors, .1), empiricalErrorQ90=quantile(errors, .9),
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
