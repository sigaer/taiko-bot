"""Played-chart PB predictions using unchanged Core, with leave-chart-out profiles.

Static chart inputs and per-chart Rating calculations are reused in memory.
Capacity profiles are rebuilt by Core after removing the target identity (also
its duplicate versions). No new predictor, Rating formula or disk cache.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from inspect import signature
import json
import re

from sakura_taiko_core.chart.catalog import _get_recommend_identity_key
from sakura_taiko_core.recommendation import estimator as core
from .actionability import PREDICTION_MODEL, PREDICTION_RULE, SCOPE_FIELDS

VERSION = 'bot-r1.7.3-pb-core-adapter/1'
# Older installed Core wheels still support the original prediction contract.
_SUPPORTS_EVIDENCE = 'evidence_out' in signature(core._estimate_with_profile).parameters


def candidates(score_index, authority, titles):
    """All valid played logical charts, regardless of crown or score-line mode."""
    rows, rejected = [], []
    for chart, score in sorted(score_index.items()):
        match = re.fullmatch(r'song:([1-9][0-9]*):course:([1-5])', chart)
        pb = score.get('pb')
        entry = authority.get(':'.join(match.groups()), {}) if match else {}
        reason = None
        if not match:
            reason = 'invalid_canonical_chart'
        elif type(pb) is not int or pb <= 0:
            reason = 'no_valid_positive_pb'
        elif (entry.get('chartId') != chart or entry.get('exists') is not True
              or entry.get('sourceSongId') != int(match[1]) or entry.get('difficulty') != int(match[2])
              or entry.get('policies', {}).get('cn_current_playable', {}).get('eligible') is not True):
            reason = 'current_cn_catalog_unavailable'
        if reason:
            rejected.append(dict(canonicalChartId=chart, reason=reason))
            continue
        song, course = map(int, match.groups())
        rows.append(dict(canonicalChartId=chart, song_id=song, level=course,
            title=titles.get(str(song)) or score.get('title') or chart,
            star=entry.get('officialStar'), currentPB=pb, crown=deepcopy(score.get('crown')),
            viewerUrl=f'https://viewer.sakura-bot.cn/songs/{song}?difficulty={course}'))
    return rows, rejected


class CorePBSession:
    def __init__(self, records, *, calculator, estimator):
        self.base = estimator.build_score_estimator_profile(records)
        # These calculations are per-chart, before Top20 aggregation. Filtering
        # them before Core rebuilds capacity is equivalent to filtering records.
        self.rating_rows = calculator.compute_all_from_userdata_records(
            records, self.base.rating_path, collapse_duplicate_versions=False)
        self.charts = estimator.load_candidate_charts(self.base.scoreline_path, self.base.song_data_path)

    def identity(self, song, course):
        return _get_recommend_identity_key(song, course, default_ids=self.base.default_ids)

    def profile_for(self, song, course):
        identity = self.identity(song, course)
        ratings = [r for r in self.rating_rows if self.identity(r.song_id, r.level) != identity]
        best = {k:v for k,v in self.base.best_map.items() if self.identity(*k) != identity}
        samples = [s for s in self.base.samples if s.identity != identity]
        stable, pb = core._build_estimator_user_profiles(ratings, best, self.charts, self.base.features_by_key)
        return replace(self.base, user_profile=stable, stable_profile=stable, pb_profile=pb, samples=samples), ratings

    def _rating_count(self, ratings):
        return len({self.identity(r.song_id, r.level) for r in ratings})

    def predict(self, row, *, scope, feature_cutoff, as_of, evidence_out=None):
        song, course = row['song_id'], row['level']
        if course not in (4, 5):
            return dict(status='unavailable', reasonCodes=['core_unsupported_course'], evidence=None)
        profile, ratings = self.profile_for(song, course)
        chart = profile.chart_by_key.get((song, course))
        if evidence_out is not None and _SUPPORTS_EVIDENCE:
            estimate = core._estimate_with_profile(profile, song, course, today=as_of.date(),
                                                   evidence_out=evidence_out)
        else:
            estimate = core._estimate_with_profile(profile, song, course, today=as_of.date())
        stable, pb = estimate.stable, estimate.pb
        identity = self.identity(song, course)
        history = profile.samples
        if hasattr(history, 'exact_pool'):
            excluded = identity not in history.positions
            exact = history.exact_pool(course)
        else:
            excluded = all(s.identity != identity for s in history)
            exact = core._select_exact_pool(history, course)
        same = len(exact) >= core.EXACT_POOL_MIN
        # A traceable hash of the actual scoring metadata, not a TJA fingerprint.
        source_hash = sha256(json.dumps(chart, sort_keys=True, ensure_ascii=False,
            separators=(',', ':'), allow_nan=False).encode()).hexdigest() if chart else None
        binding = {k:scope.get(k) for k in SCOPE_FIELDS}
        binding.update(canonicalChartId=row['canonicalChartId'], sourceHash=source_hash)
        reasons = []
        if chart is None: reasons.append('core_scoring_metadata_missing')
        if estimate.data_sufficiency != 'ok': reasons.append('core_'+estimate.data_sufficiency)
        if stable is None or pb is None: reasons.append('core_estimate_missing')
        if estimate.current_score is None: reasons.append('core_current_pb_lookup_unavailable')
        elif estimate.current_score != row['currentPB']: reasons.append('core_current_pb_identity_mismatch')
        if not excluded: reasons.append('target_identity_not_excluded')
        evidence = dict(scope=binding, identityVerified=not any(r in reasons for r in (
            'core_current_pb_identity_mismatch','target_identity_not_excluded')),
            availability='active', targetSupported=True, knownAt=as_of.isoformat(),
            evidenceRefs=[VERSION, 'score-snapshot:'+scope['scoreRevision'], 'scoreline:'+str(source_hash)],
            rating=dict(sampleCount=self._rating_count(ratings),
                modelVersion='bot-core-v1-ai-top20', scoreRevision=scope['scoreRevision']),
            prediction=dict(modelVersion=PREDICTION_MODEL, sufficiencyRuleRef=PREDICTION_RULE,
                canonicalChartId=row['canonicalChartId'], scoreRevision=scope['scoreRevision'],
                stableNeighborCount=stable.neighbor_count if stable else None,
                pbNeighborCount=pb.neighbor_count if pb else None,
                poolKind='same_difficulty' if same else 'pooled',
                poolCount=len(exact) if same else len(profile.samples),
                targetIdentityExcluded=excluded, dataSufficiency=estimate.data_sufficiency,
                featureCutoff=feature_cutoff.isoformat() if feature_cutoff else None,
                generatedAt=as_of.isoformat(), knownAt=as_of.isoformat()),
            estimate=dict(stableScore=stable.score if stable else None, pbScore=pb.score if pb else None,
                currentBestScore=estimate.current_score, scoreUpperBound=estimate.score_ceiling_35ips,
                reliability=estimate.reliability / 100))
        return dict(version=VERSION, status='available' if not reasons else 'unavailable', reasonCodes=reasons,
            stableScoreEstimate=stable.score if stable else None, predictedPB=pb.score if pb else None,
            scoreCeiling=estimate.score_ceiling_35ips or None,
            scoreCeilingMeaning='Core modeled score ceiling at 35 roll hits/sec; not an absolute physical maximum',
            stableGain=stable.score-row['currentPB'] if stable else None,
            pbGain=pb.score-row['currentPB'] if pb else None,
            reliability=estimate.reliability / 100, stableNeighborCount=stable.neighbor_count if stable else None,
            pbNeighborCount=pb.neighbor_count if pb else None, dataSufficiency=estimate.data_sufficiency,
            familyId='song:'+str(profile.default_ids.get(song,song)), evidence=evidence,
            provenance=dict(sourceHash=source_hash, sourceKind='official-resolved-scoreline-metadata',
                targetExcludedFromCapacityAndNeighbors=excluded,
                currentPBUsedOnlyForDescription=True, notSuccessProbability=True))
