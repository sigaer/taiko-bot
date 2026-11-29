from copy import deepcopy
from datetime import timedelta
import unittest

from taiko_bot.recommendation_pilot.actionability import target_hash
from taiko_bot.recommendation_pilot.technical_features_r13 import VERSION as FEATURE_VERSION
from taiko_bot.recommendation_pilot.training_match_r13 import evaluate_training_match, SCOPE_KEYS
from test_actionability_r11 import training_fixture


def feature_fixture(scope, value=20, dimension='stamina'):
    binding = {key: scope[key] for key in ('canonicalChartId', 'chartRevision', 'sourceHash')}
    name, body, coverage = {
        'stamina': ('sustained_load', {'longestSeconds': value}, 'all-selected-course-supported-timing'),
        'speed': ('local_density', {'maxBarNotesPerSecond': value}, 'all-selected-course-supported-timing'),
        'complex': ('grid_runs', {'16': {'longestMixedRun': value}}, 'all-selected-bars-small-notes'),
    }[dimension]
    feature = dict(**binding, status='available', extractorVersion=FEATURE_VERSION,
                   coverage=coverage, limitations=['notation-only-not-hand-technique'], value=body)
    return dict(status='available', extractorVersion=FEATURE_VERSION, binding=binding, features={name: feature})


def fixture(dimension='stamina'):
    action, evidence, now = training_fixture()
    action['target']['dimension'] = dimension
    evidence['training']['dimension'] = dimension
    evidence['training']['feature']['dimension'] = dimension
    action['targetHash'] = target_hash(action)
    evidence['loadFit']['targetHash'] = action['targetHash']
    scope = {key: action[key] for key in SCOPE_KEYS}
    scope['targetDimension'] = dimension
    candidate = dict(scope=scope, action=action, evidence=evidence,
                     technicalFeatures=feature_fixture(scope, dimension=dimension))
    player = dict(scope={key: scope[key] for key in ('catalogRevision', 'scoreRevision')}, referenceCharts=[])
    for index in range(2):
        ref_scope = dict(scope, canonicalChartId=f'synthetic:{index+2}:4',
                         chartRevision=f'chart-{index+2}', sourceHash=f'source-{index+2}')
        player['referenceCharts'].append(dict(scope=ref_scope,
            technicalFeatures=feature_fixture(ref_scope, dimension=dimension),
            competency=dict(scope=deepcopy(ref_scope), targetDimension=dimension,
                status='demonstrated', sourceKind='verified_attempt', knownAt=now.isoformat(),
                occurredAt=now.isoformat(),
                evidenceRef=f'synthetic-technical-observation-{index}')))
    player['prerequisites'] = dict(scope=deepcopy(scope), targetDimension=dimension, status='met',
        sourceKind='explicit_technical_assessment', knownAt=now.isoformat(), evidenceRef='synthetic-prerequisites')
    player['prerequisites']['assessedAt'] = now.isoformat()
    return candidate, player, now


def run(candidate, player, now, dimension='stamina'):
    return evaluate_training_match(candidate, target_dimension=dimension, player_evidence=player, as_of=now)


class TrainingMatchR13Tests(unittest.TestCase):
    def test_positive_independent_signals_keep_original_type_gate(self):
        for dimension in ('stamina', 'speed', 'complex'):
            candidate, player, now = fixture(dimension)
            original = deepcopy((candidate, player))
            result = run(candidate, player, now, dimension)
            with self.subTest(dimension=dimension):
                self.assertTrue(result['eligibleReplacement'])
                self.assertEqual(result['actionability']['readiness'], 'ready_now')
                self.assertEqual(result['physicalTechnicalTrainingPotential']['status'], 'possible')
                self.assertEqual(result['ratingGrowthPotential']['status'], 'unknown')
                self.assertFalse(result['experimentalPolicy']['validated'])
                self.assertEqual(original, (candidate, player))

    def test_rating_saturation_does_not_erase_physical_practice_opportunity(self):
        candidate, player, now = fixture()
        player['ratingGrowth'] = dict(scope=deepcopy(candidate['scope']), targetDimension='stamina',
            maximumAttainableValue=8, currentTop20Cutoff=9, evidenceRef='synthetic-ceiling',
            sourceKind='existing_v1_analytic_ceiling', knownAt=now.isoformat())
        result = run(candidate, player, now)
        self.assertEqual(result['ratingGrowthPotential']['status'], 'limited')
        self.assertEqual(result['physicalTechnicalTrainingPotential']['status'], 'possible')
        self.assertTrue(result['eligibleReplacement'])

    def test_insufficient_relative_workload_separate_from_overload(self):
        for value, signal, status, reason in (
                (17.9, 'skillStimulus', 'limited', 'BELOW_REFERENCE_WORKLOAD'),
                (24.01, 'difficultyFit', 'blocked', 'STRUCTURAL_LOAD_ABOVE_EXPERIMENTAL_BOUND')):
            candidate, player, now = fixture()
            candidate['technicalFeatures'] = feature_fixture(candidate['scope'], value)
            result = run(candidate, player, now)
            self.assertFalse(result['eligibleReplacement'])
            self.assertEqual(result[signal]['status'], status)
            self.assertIn(reason, result[signal]['reasonCodes'])
        for value in (18, 24):
            candidate, player, now = fixture()
            candidate['technicalFeatures'] = feature_fixture(candidate['scope'], value)
            self.assertTrue(run(candidate, player, now)['eligibleReplacement'])

    def test_snapshots_df_and_pb_do_not_prove_competence_or_zero_stimulus(self):
        candidate, player, now = fixture()
        candidate['row'] = dict(score=1200000, crown='DF', bpm=300, sixDimensions={'stamina': 100})
        for reference in player['referenceCharts']:
            reference['competency']['sourceKind'] = 'score_observation'
        result = run(candidate, player, now)
        self.assertEqual(result['skillStimulus']['status'], 'unknown')
        self.assertFalse(result['eligibleReplacement'])
        self.assertEqual(result['physicalTechnicalTrainingPotential']['status'], 'unknown')

    def test_prerequisite_mismatch_and_unknown_veto_without_changing_profile(self):
        for status, expected in (('mismatch', 'blocked'), ('unknown', 'unknown')):
            candidate, player, now = fixture()
            player['prerequisites']['status'] = status
            original = deepcopy(player)
            result = run(candidate, player, now)
            self.assertEqual(result['prerequisites']['status'], expected)
            self.assertFalse(result['eligibleReplacement'])
            self.assertEqual(original, player)

    def test_missing_stale_or_duplicate_independent_references_abstain(self):
        for fault in ('absent', 'one', 'duplicate', 'source-alias', 'candidate', 'stale', 'old-observation',
                      'future', 'observation-after-known', 'wrong-player', 'wrong-dimension'):
            candidate, player, now = fixture()
            refs = player['referenceCharts']
            if fault == 'absent': player.pop('referenceCharts')
            elif fault == 'one': player['referenceCharts'] = refs[:1]
            elif fault == 'duplicate': player['referenceCharts'] = [refs[0], deepcopy(refs[0])]
            elif fault == 'source-alias':
                aliased = deepcopy(refs[0])
                aliased['scope']['canonicalChartId'] = 'synthetic:alias:4'
                aliased['competency']['scope'] = deepcopy(aliased['scope'])
                aliased['technicalFeatures'] = feature_fixture(aliased['scope'])
                player['referenceCharts'] = [refs[0], aliased]
            elif fault == 'candidate': refs[0]['scope']['canonicalChartId'] = candidate['scope']['canonicalChartId']
            elif fault == 'stale': refs[0]['competency']['knownAt'] = (now-timedelta(days=31)).isoformat()
            elif fault == 'old-observation': refs[0]['competency']['occurredAt'] = (now-timedelta(days=31)).isoformat()
            elif fault == 'future': refs[0]['competency']['knownAt'] = (now+timedelta(seconds=1)).isoformat()
            elif fault == 'observation-after-known': refs[0]['competency']['occurredAt'] = (now+timedelta(seconds=1)).isoformat()
            elif fault == 'wrong-player': refs[0]['scope']['scoreRevision'] = 'other-score'
            elif fault == 'wrong-dimension': refs[0]['competency']['targetDimension'] = 'speed'
            with self.subTest(fault=fault):
                self.assertFalse(run(candidate, player, now)['eligibleReplacement'])
                self.assertEqual(run(candidate, player, now)['skillStimulus']['status'], 'unknown')

    def test_binding_revision_feature_coverage_and_unsupported_semantics(self):
        for fault in ('chart', 'source', 'catalog', 'player', 'dimension', 'feature-source', 'coverage', 'extractor', 'branch'):
            candidate, player, now = fixture()
            feature = candidate['technicalFeatures']['features']['sustained_load']
            if fault == 'chart': candidate['scope']['chartRevision'] = 'other'
            elif fault == 'source': candidate['scope']['sourceHash'] = 'other'
            elif fault == 'catalog': candidate['scope']['catalogRevision'] = 'other'
            elif fault == 'player': candidate['scope']['scoreRevision'] = 'other'
            elif fault == 'dimension': candidate['scope']['targetDimension'] = 'speed'
            elif fault == 'feature-source': feature['sourceHash'] = 'other'
            elif fault == 'coverage': feature['coverage'] = 'partial-unknown'
            elif fault == 'extractor': feature['extractorVersion'] = 'unknown'
            elif fault == 'branch': feature['status'] = 'unknown'
            with self.subTest(fault=fault): self.assertFalse(run(candidate, player, now)['eligibleReplacement'])

    def test_technical_features_never_override_dedicated_evaluator(self):
        for fault in ('missing', 'source', 'chart', 'subtype', 'target', 'insufficient', 'unsupported-estimate'):
            candidate, player, now = fixture()
            if fault == 'missing': candidate.pop('evidence')
            elif fault == 'source': candidate['action']['sourceHash'] = 'other'
            elif fault == 'chart': candidate['action']['chartRevision'] = 'other'
            elif fault == 'subtype': candidate['action']['subtype'] = 'interest_discovery'
            elif fault == 'target': candidate['action']['target']['dimension'] = 'speed'
            elif fault == 'insufficient': candidate['evidence']['rating']['sampleCount'] = 1
            elif fault == 'unsupported-estimate': candidate['evidence']['estimate']['stableScore'] = None
            with self.subTest(fault=fault): self.assertFalse(run(candidate, player, now)['eligibleReplacement'])

    def test_malformed_optional_evidence_and_unknown_dimensions(self):
        for value in (None, [], True, 'unknown'):
            candidate, player, now = fixture()
            for key in ('referenceCharts', 'prerequisites', 'ratingGrowth'):
                bad = deepcopy(player); bad[key] = value
                with self.subTest(key=key, value=value):
                    result = run(candidate, bad, now)
                    self.assertIsInstance(result['eligibleReplacement'], bool)
        for dimension in ('rhythm', 'big_song', 'accuracy_power', 'unknown', []):
            candidate, player, now = fixture()
            candidate['scope']['targetDimension'] = dimension
            result = run(candidate, player, now, dimension)
            self.assertFalse(result['eligibleReplacement'])
            self.assertEqual(result['technicalRelevance']['status'], 'unknown')
        with self.assertRaises(ValueError):
            run({}, {}, now.replace(tzinfo=None))

    def test_expired_prerequisite_not_rescued_by_fresh_score_snapshot(self):
        candidate, player, now = fixture()
        player['prerequisites']['knownAt'] = (now-timedelta(days=31)).isoformat()
        player['latestScoreObservation'] = dict(knownAt=now.isoformat(), pb=1200000, crown='DF')
        self.assertFalse(run(candidate, player, now)['eligibleReplacement'])


if __name__ == '__main__':
    unittest.main()
