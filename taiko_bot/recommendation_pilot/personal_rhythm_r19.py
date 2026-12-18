"""Continuous, family-isolated rhythm residual associations for each model."""
from statistics import median
from .intelligence_r19 import GENERAL_FEATURES, family_summary, number, quantile, scales
from .rhythm_features_r19 import RHYTHM_FEATURES
from .neighbor_index_r19 import NeighborIndex

GROUPS = ('ordinary_16', 'continuous_12', 'continuous_24', 'mixed_12_24', 'other_mixed')


class RhythmProfile:
    def __init__(self, calibration, rhythm):
        self.calibration = calibration; self.rhythm = rhythm
        def observed(rows):
            result = []
            for row, adjusted in rows:
                structure = rhythm.get(row['canonicalChartId'], {})
                if not structure.get('eligibleForProfile') or not structure.get('features'):
                    continue
                if adjusted is None:
                    bias = calibration.bias(row)
                    if bias is None:
                        continue
                    adjusted = row['normalizedResidual'] - bias
                result.append(dict(row, features=dict(row['features'], **structure['features']),
                    adjustedResidual=adjusted, groups=structure['groups']))
            return result
        if calibration.mode.startswith('local-'):
            calibration.fit_index.prime(calibration.fit, int(calibration.mode.split('-')[1]))
        self.train = observed((row, None) for row in calibration.fit)
        self.audit = observed(calibration.audited_rows)
        self.scale = scales(self.train, GENERAL_FEATURES+RHYTHM_FEATURES)
        self.train_index = NeighborIndex(self.train, self.scale)
        self.audit_index = NeighborIndex(self.audit, self.scale)
        self.train_index.prime(self.audit, 5)
        radii = []
        for row in self.audit:
            near = self.train_index.nearest_rows(row, 5)
            if len(near) >= 5: radii.append(near[4][0])
        self.radius = quantile(radii, .9)

    def prime(self, targets):
        self.calibration.error_index.prime(targets, 24)
        if self.calibration.mode.startswith('local-'):
            self.calibration.fit_index.prime(targets, int(self.calibration.mode.split('-')[1]))
        if self.radius is not None:
            items = []
            for target in targets:
                structure = self.rhythm.get(target['canonicalChartId'], {})
                if structure.get('eligibleForProfile') and structure.get('features'):
                    items.append(dict(target, features=dict(target['features'], **structure['features'])))
            self.train_index.prime(items, 24)
            self.audit_index.prime(items, 24)

    def profile(self):
        groups = {}
        for group in GROUPS:
            train = [r for r in self.train if group in r['groups']]
            audit = [r for r in self.audit if group in r['groups']]
            groups[group] = self.association(train, audit)
        return dict(groups=groups, sampleCount=len(self.train)+len(self.audit),
            familyCount=len({r['familyId'] for r in self.train+self.audit}),
            causalWeaknessClaimed=False, protocol='inner OOF residual fitting/audit families; final holdout not used')

    def association(self, train, audit):
        a = family_summary(train, 'adjustedResidual'); b = family_summary(audit, 'adjustedResidual')
        raw_a = family_summary(train); raw_b = family_summary(audit)
        state = 'Unknown'; adjustment = 0.0
        tolerance = self.calibration.thresholds.get('strongError')
        if a['familyCount'] >= 5 and b['familyCount'] >= 5 and tolerance is not None:
            # Distribution sign must replicate; a single song cannot create it.
            if a['q75'] < 0 and b['q75'] < 0 and abs(a['median']) > tolerance:
                state = 'Systematic Overprediction'
                # Correction magnitude is learned in fit only, verified in audit.
                before = median(abs(r['adjustedResidual']) for r in audit)
                after = median(abs(r['adjustedResidual']-a['median']) for r in audit)
                if after < before: adjustment = a['median']
            elif abs(a['median']) <= tolerance and abs(b['median']) <= tolerance:
                state = 'Normal Performance'
        return dict(status=state, train=a, audit=b, rawTrain=raw_a, rawAudit=raw_b,
            trainHoldoutAgreement=(state != 'Unknown'), normalizedAdjustment=adjustment,
            interpretation='Negative residual means model overprediction; not proof of an intrinsic player weakness')

    def match(self, target, *, explain=True):
        structure = self.rhythm.get(target['canonicalChartId'], {})
        if not structure.get('eligibleForProfile') or not structure.get('features'):
            return dict(status='Unknown', reason='real_rhythm_features_unavailable', normalizedAdjustment=0, matches=[])
        if self.radius is None:
            return dict(status='Unknown', reason='rhythm_reference_insufficient', normalizedAdjustment=0, matches=[])
        item = dict(target, features=dict(target['features'], **structure['features']))
        def within(index):
            rows = index.nearest(item, 24) if explain else index.nearest_rows(item, 24)
            return [p for p in rows if p[0] <= self.radius]
        train, audit = within(self.train_index), within(self.audit_index)
        result = self.association([p[1] for p in train], [p[1] for p in audit])
        if not explain:
            return result
        result.update(featureSimilarity=median(1/(1+d) for d,_,_ in train) if train else None,
            groups=structure.get('groups'), matches=[dict(canonicalChartId=r['canonicalChartId'],
                familyId=r['familyId'], distance=d, similarity=1/(1+d), majorDifferences=diff,
                residual=r['residual'], adjustedResidual=r['adjustedResidual'], role=role)
                for role, rows in (('fit',train),('audit',audit)) for d,r,diff in rows],
            sameCourseRequired=False, sameStarRequired=False, targetFamilyExcluded=True,
            statusReason='continuous structure and public demand distance; measured audit radius')
        return result


def combine(per_model):
    values = list(per_model.values()); statuses = [p['status'] for p in values]
    negative = [s == 'Systematic Overprediction' for s in statuses]
    return dict(status='Systematic Underperformance' if len(values)==2 and all(negative)
                else 'Systematic Overprediction' if any(negative)
                else 'Normal Performance' if values and all(s=='Normal Performance' for s in statuses)
                else 'Unknown', perModel=per_model,
        interpretation='Underperformance relative to both fitted models only; causal technical weakness remains unproven')
