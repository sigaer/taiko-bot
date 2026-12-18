"""Family-isolated adapters. Original Core and V2 algorithms stay unchanged."""
from copy import deepcopy
from dataclasses import replace
from .pb_prediction_r173 import CorePBSession
from .history_index import indexed
from .v2_prediction_r18 import V2PBSession
from .v2_neighbors import V2Neighbors


class GroupedCoreSession(CorePBSession):
    def restrict(self, families):
        self.allowed = frozenset(families)
        self.cached_profiles = {}
        self._counted_ratings = None

    def _rating_count(self, ratings):
        # profile_for returns the same list while the training split is unchanged.
        if self._counted_ratings is not ratings:
            self._sample_count = super()._rating_count(ratings)
            self._counted_ratings = ratings
        return self._sample_count

    def family(self, song):
        return 'song:'+str(getattr(self,'family_ids',self.base.default_ids).get(song, song))

    def profile_for(self, song, course):
        from sakura_taiko_core.recommendation import estimator as core
        family = self.family(song)
        key = family if family in self.allowed else None
        if key not in self.cached_profiles:
            allowed = self.allowed-{family}
            ratings = [r for r in self.rating_rows if self.family(r.song_id) in allowed]
            best = {k: v for k, v in self.base.best_map.items() if self.family(k[0]) in allowed}
            samples = [s for s in self.base.samples if self.family(s.song_id) in allowed]
            stable, pb = core._build_estimator_user_profiles(ratings, best, self.charts, self.base.features_by_key)
            # Keep descriptive PB lookup only; Core target likelihood passes entry=None.
            self.cached_profiles[key] = (replace(self.base, user_profile=stable,
                stable_profile=stable, pb_profile=pb, samples=indexed(samples)), ratings)
        return self.cached_profiles[key]

    def predict(self, row, *, explain=True, **kwargs):
        from sakura_taiko_core.recommendation import estimator as core
        selected = {} if explain else None
        result = super().predict(row, evidence_out=selected, **kwargs)
        result.update(model='V1', rollSpeedIPS=20, referenceRollSpeedIPS=20,
                      referenceScoreCeiling=result.get('scoreCeiling'))
        result['scoreCeilingMeaning'] = 'Core modeled ceiling at 20 IPS; not a physical maximum'
        result['familyId'] = self.family(row['song_id'])
        result['neighborEvidence'] = []
        if result.get('status') != 'available':
            return result
        profile, _ = self.profile_for(row['song_id'], row['level'])
        chart = profile.chart_by_key[(row['song_id'], row['level'])]
        feature = core.resolve_chart_feature(song_id=row['song_id'], level=row['level'],
            title_key=profile.title_keys_by_id.get(row['song_id'], '') or core.chart_title_key(chart),
            features_by_key=profile.features_by_key, features_by_title_level=profile.features_by_title_level)
        result['sixDimensionDemand'] = core.required_dims_for_target_accuracy(
            feature=feature, target_accuracy=.98, const_table=profile.const_table)
        if not explain:
            return result
        if selected:
            neighbors, precision = selected['neighbors'], selected['precision']
        else:
            neighbors, precision = core._select_chart_evidence(
                profile.samples, core._chart_vector(chart, feature), row['level'])

        def evidence(items):
            return [dict(canonicalChartId=f'song:{s.song_id}:course:{s.level}',
                familyId=self.family(s.song_id), distance=d, pbRatio=s.score_ratio,
                difficulty=s.const_value) for s, d in items]
        result['neighborEvidence'] = evidence(neighbors)
        result['neighborFamilies'] = sorted({r['familyId'] for r in result['neighborEvidence']})
        result['precisionNeighborEvidence'] = evidence(precision)
        result['sixDimensionReferenceAccuracy'] = .98
        result['capacity'] = dict(stable=vars(profile.stable_profile), pb=vars(profile.pb_profile))
        result['provenance'].update(songFamilyExcluded=True, trainingFamilyCount=len(self.allowed-{self.family(row['song_id'])}))
        result['evidence']['prediction']['rollSpeedIPS'] = 20
        return result


class GroupedV2Session(V2PBSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._neighbors_by_course = {}
        self._pool_families = {r['family'] for r in self.training}
        self._pools = {}

    def restrict(self, families):
        self._neighbors_by_course.clear()
        # Restore all eligible observations before applying this exact split;
        # R1.8's historical hash split does not define R1.9 training membership.
        self.training = sorted((r for r in self.items.values() if r['family'] in families
            and r['vector'] and type(r['pb']) is int and 0 < r['pb'] <= r['ceiling']), key=lambda r: r['chart'])
        self._pool_families = {r['family'] for r in self.training}
        self._pools = {}

    def _training_pool(self, target):
        family = target['family']
        key = target['course'], family if family in self._pool_families else None
        if key not in self._pools:
            self._pools[key] = super()._training_pool(target)
        unique, scales = self._pools[key]
        # Returned predictions own their explanation arrays.
        return unique, list(scales)

    def _neighbors(self, target, unique, scales):
        # Only cache the shared, family-disjoint pool. A leave-one-family-out
        # pool belongs to just one target and should not retain another matrix.
        if target['family'] in self._pool_families:
            return super()._neighbors(target, unique, scales)
        course = target['course']
        index = self._neighbors_by_course.get(course)
        if index is None or index.pool is not unique:
            index = self._neighbors_by_course[course] = V2Neighbors(unique, scales)
        result = index.nearest(target['vector'])
        return super()._neighbors(target, unique, scales) if result is None else result

    def predict(self, chart, *, explain=True, **kwargs):
        result = super().predict(chart, **kwargs)
        if not explain:
            return result
        result.update(model='V2', stablePBProxy=result.get('stableScoreEstimate'), stableScoreEstimate=None,
            stableSupported=False, stableInterpretation='Unsupported: cross-chart PB Q25 is not stable performance')
        result['estimateSemantics']['stableScoreEstimate'] = 'unsupported'
        result['neighborEvidence'] = result.get('provenance', {}).get('neighborEvidence', [])
        result['neighborFamilies'] = sorted({r['familyId'] for r in result['neighborEvidence']})
        if result.get('evidence'):
            result['evidence'] = deepcopy(result['evidence'])
            result['evidence']['estimate']['stableScore'] = None
            result['provenance'].update(songFamilyExcluded=True, split='R1.9 explicit training families only')
        return result
