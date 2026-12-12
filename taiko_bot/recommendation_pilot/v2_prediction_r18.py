"""Independent V2-feature local PB model; no Core score prediction or Rating fit.

Policy fixed before owner replay: train families only, same course, max IQR
distance <= 1, at least 6 and at most 24 distinct-family neighbors. Q25 of
PB/ceiling supplies a conservative stable proxy, Q50 supplies the PB estimate.
These are cross-chart PB statistics, never attempt quantiles or probabilities.
"""
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil, isfinite
from .actionability import SCOPE_FIELDS
from .actionability_r18 import V2_MODEL, V2_RULE
from .personal_rhythm_r18 import split_family
from .scoring_r18 import ROLL_SPEED_IPS

FEATURES = ('sub_constant_1', 'main_constant', 'sub_constant_2', 'stamina',
            'handspeed', 'burst', 'complex', 'rhythm', 'total_notes', 'rollFraction')


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                            separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def quantile(values, q):
    """Nearest-rank empirical quantile; never a weighted prediction blend."""
    ordered = sorted(values)
    return ordered[max(0, ceil(q * len(ordered))-1)]


def features(chart, metadata, ceiling):
    values = asdict(chart)
    if (chart.total_notes <= 0 or chart.total_notes != metadata.get('max_combo')
            or type(ceiling) is not int or ceiling <= 0):
        return None
    note_points = chart.total_notes * metadata.get('initial_points', 0)
    if not 0 < note_points <= ceiling:
        return None
    values['rollFraction'] = (ceiling-note_points)/ceiling
    vector = tuple(values[k] for k in FEATURES)
    return vector if all(type(v) in (int, float) and isfinite(v) and v >= 0 for v in vector) else None


class V2PBSession:
    def __init__(self, rows, *, dataset, metadata, ceilings, default_ids, input_revision):
        self.input_revision = input_revision
        self.dataset_revision = dataset.revision
        self.items = {}; self.training = []
        for row in rows:
            key = row['song_id'], row['level']; chart = row['canonicalChartId']
            family = 'song:'+str(default_ids.get(key[0], key[0]))
            v2 = dataset.song_map.get(key); scoring = metadata.get(key)
            ceiling = ceilings.get(key)
            vector = features(v2, scoring, ceiling) if v2 and scoring else None
            pb = row['currentPB']
            item = dict(chart=chart, family=family, course=key[1], vector=vector,
                        ceiling=ceiling, pb=pb, metadata=scoring, v2=asdict(v2) if v2 else None)
            self.items[chart] = item
            if (vector and type(pb) is int and 0 < pb <= ceiling
                    and split_family(family) == 'train'):
                self.training.append(item)
        self.training.sort(key=lambda r:r['chart'])

    def predict(self, chart, *, scope, feature_cutoff, as_of):
        target = self.items[chart]; family = target['family']; ceiling = target['ceiling']
        base = dict(version=V2_MODEL, independentAlgorithm=V2_MODEL, canonicalChartId=chart,
            candidateCovered=target['vector'] is not None, inputRevision=self.input_revision,
            personalPB=target['pb'], familyId=family, status='unavailable', evidence=None,
            scoreCeiling=ceiling, stableScoreEstimate=None, predictedPB=None,
            stableNeighborCount=0, pbNeighborCount=0, reliability=0,
            scoreCeilingMeaning=f'Shared scoring mechanics at {ROLL_SPEED_IPS} roll hits/sec; not a physical maximum',
            referenceScoreCeiling=ceiling,referenceRollSpeedIPS=ROLL_SPEED_IPS,
            estimateSemantics=dict(stableScoreEstimate='personal-stable-score', predictedPB='personal-pb-score'),
            stableInterpretation='Conservative Q25 cross-chart PB ratio proxy; repeat-play stability unobserved',
            pbInterpretation='Q50 cross-chart PB ratio estimate; no future-attempt probability',
            reasonCodes=[])
        if not target['vector']:
            base['reasonCodes'] = ['v2_chart_or_scoring_metadata_missing_or_inconsistent']; return base
        # Holdout labels never enter training, even when another holdout is the target.
        unique, scales = self._training_pool(target)
        if len(unique) < 20:
            base['reasonCodes'] = ['v2_training_family_insufficient']; return base
        neighbors = self._neighbors(target, unique, scales)
        base.update(stableNeighborCount=len(neighbors), pbNeighborCount=len(neighbors))
        if len(neighbors) < 6:
            base['reasonCodes'] = ['v2_local_neighbors_insufficient']; return base
        ratios = [r['pb']/r['ceiling'] for _,r in neighbors]
        stable = min(ceiling, int(quantile(ratios, .25)*ceiling)//100*100)
        pb = min(ceiling, int(quantile(ratios, .5)*ceiling)//100*100)
        spread = quantile(ratios, .75)-quantile(ratios, .25)
        reliability = .8 if len(neighbors) >= 12 and neighbors[-1][0] <= .5 and spread <= .05 else .6
        source_hash = digest(dict(v2=target['v2'], scoring=target['metadata'], dataset=self.dataset_revision,
                                 rollSpeedIPS=ROLL_SPEED_IPS))
        binding = {k:scope.get(k) for k in SCOPE_FIELDS}
        binding.update(canonicalChartId=chart, sourceHash=source_hash)
        provenance = dict(sourceHash=source_hash, datasetSha256=self.dataset_revision,rollSpeedIPS=ROLL_SPEED_IPS,
            targetExcludedFromCapacityAndNeighbors=True, currentPBUsedOnlyForDescription=True,
            notSuccessProbability=True, trainingFamilies=sorted(unique),
            split='r18-fixed-split: sha256 family mod4; train only',
            featureNames=list(FEATURES), scaleIQR=scales,
            neighborEvidence=[dict(canonicalChartId=r['chart'], familyId=r['family'], distance=d,
                                   personalPB=r['pb'], scoreCeiling=r['ceiling']) for d,r in neighbors],
            ratioQ25=quantile(ratios,.25),ratioQ50=quantile(ratios,.5),ratioIQR=spread,
            reliabilityMeaning='Experimental evidence tier, not calibrated confidence or success rate')
        evidence = dict(scope=binding, identityVerified=True, availability='active', targetSupported=True,
            knownAt=as_of.isoformat(), evidenceRefs=[V2_MODEL, V2_RULE, 'v2-dataset:'+self.dataset_revision,
                'score-snapshot:'+scope['scoreRevision']],
            rating=dict(sampleCount=len(unique), modelVersion='v2-personal-pb-portfolio/1', scoreRevision=scope['scoreRevision']),
            prediction=dict(modelVersion=V2_MODEL,sufficiencyRuleRef=V2_RULE,canonicalChartId=chart,
                scoreRevision=scope['scoreRevision'],stableNeighborCount=len(neighbors),pbNeighborCount=len(neighbors),
                poolKind='same_difficulty',poolCount=len(unique),targetIdentityExcluded=True,dataSufficiency='ok',
                featureCutoff=feature_cutoff.isoformat(),generatedAt=as_of.isoformat(),knownAt=as_of.isoformat()),
            estimate=dict(stableScore=stable,pbScore=pb,currentBestScore=target['pb'],scoreUpperBound=ceiling,
                          reliability=reliability))
        base.update(status='available',stableScoreEstimate=stable,predictedPB=pb,reliability=reliability,
            dataSufficiency='ok',provenance=provenance,evidence=evidence)
        return base

    def _neighbors(self, target, unique, scales):
        pool = list(unique.values())
        def distance(r):
            return max(abs(a-b)/s if s > 0 else 0 if a == b else float('inf')
                       for a,b,s in zip(target['vector'], r['vector'], scales))
        nearest = sorted(((distance(r), r) for r in pool), key=lambda p:(p[0],p[1]['chart']))
        return [(d,r) for d,r in nearest if d <= 1][:24]

    def _training_pool(self, target):
        # Deduplicate before scale estimation; preserve the original chart order.
        unique = {}
        for row in self.training:
            if row['family'] != target['family'] and row['course'] == target['course']:
                unique.setdefault(row['family'], row)
        pool = list(unique.values())
        scales = ([quantile([r['vector'][i] for r in pool], .75)-quantile([r['vector'][i] for r in pool], .25)
                   for i in range(len(FEATURES))] if len(pool) >= 20 else [])
        return unique, scales


def holdout_report(predictions, rhythm):
    rows=[]
    for chart,p in sorted(predictions.items()):
        if p['status'] != 'available' or split_family(p['familyId']) != 'holdout': continue
        if type(p['personalPB']) is not int or not 0 < p['personalPB'] <= p['scoreCeiling']: continue
        rows.append(dict(canonicalChartId=chart,familyId=p['familyId'],actualPB=p['personalPB'],
            predictedPB=p['predictedPB'],residual=p['personalPB']-p['predictedPB'],
            normalizedResidual=(p['personalPB']-p['predictedPB'])/p['scoreCeiling'],
            groups=rhythm.get(chart,{}).get('groups',[])))
    return dict(model=V2_MODEL,count=len(rows),families=len({r['familyId'] for r in rows}),rows=rows,
        meanAbsoluteResidual=sum(abs(r['residual']) for r in rows)/len(rows) if rows else None,
        meanNormalizedAbsoluteResidual=sum(abs(r['normalizedResidual']) for r in rows)/len(rows) if rows else None,
        trainingProtocol='All holdout-family labels excluded from every V2 prediction; training targets leave family out',
        claimedGeneralizationImprovement=False,
        limitation='Cross-chart snapshot holdout, not future attempts; V1 frozen LOO has different training membership')
