from copy import deepcopy
import unittest
from test_intelligence_r19 import fixture
from test_pb_r173 import NOW
from taiko_bot.recommendation_pilot.target_engine_r19 import select_targets
from taiko_bot.recommendation_pilot.target_acceptance_r191 import refine
from taiko_bot.recommendation_pilot.evidence_r191 import simple_structure, structure_limits


def inputs():
    r, p, q, fit = fixture()
    for name in q:
        q[name].update(targetExcluded=True, sourceFamilies=[f'song:{i}' for i in range(2, 8)])
        p[name]['neighborFamilies'] = [f'song:{i}' for i in range(2, 14)]
    structure = dict(eligible=True)
    residuals = {n: dict(familyCount=6, families=[f'song:{i}' for i in range(2, 8)], q75=.01) for n in q}
    return r, p, q, fit, structure, residuals


def run_case(r, p, q, fit, structure, residuals, owner_feedback=()):
    before = select_targets(r, p, q, fit, variant='Full Model', ceiling=r['scoreCeiling'], as_of=NOW)
    after = refine(r, before, p, q, fit, structure, residuals, as_of=NOW, owner_feedback=owner_feedback)
    return before, after


def neutral(fit):
    fit.update(status='Normal Performance', perModel={n: dict(status='Normal Performance',
        train={'familyCount': 6}, audit={'familyCount': 6}, normalizedAdjustment=0) for n in ('V1', 'V2')})


def challenge_inputs():
    r, p, q, fit, structure, residuals = inputs()
    p['V1'].update(stableScoreEstimate=990000, predictedPB=1000000)
    p['V1']['evidence']['estimate'].update(stableScore=990000, pbScore=1000000)
    q['V1'].update(correctedPB=985000, interval=[960000, 1000000])
    q['V2'].update(correctedPB=980000, interval=[955000, 1000000])
    neutral(fit)
    return r, p, q, fit, structure, residuals


class AcceptanceR191Tests(unittest.TestCase):
    def test_unreplicated_multi_family_negative_evidence_blocks_targets(self):
        r, p, q, fit, structure, errors = inputs()
        fit['perModel']['V1'].update(train={'familyCount': 3, 'q75': -.02, 'median': -.06},
                                   audit={'familyCount': 1, 'median': -.01})
        before, after = run_case(r, p, q, fit, structure, errors)
        self.assertIsNotNone(before['targets']['stable']['executableTarget'])
        self.assertEqual(after['confidence'], 'Low')
        self.assertTrue(all(t['action'] is None for t in after['targets'].values()))
        self.assertEqual(fit['status'], 'Unknown')

    def test_single_negative_family_cannot_establish_veto(self):
        r, p, q, fit, structure, errors = inputs()
        fit['perModel']['V1'].update(train={'familyCount': 1, 'q75': -.1, 'median': -.1})
        _, after = run_case(r, p, q, fit, structure, errors)
        self.assertFalse(after['acceptance']['negativeStructureEvidence'])
        self.assertIsNotNone(after['targets']['stable']['action'])

    def test_unknown_structure_does_not_auto_block_or_promote(self):
        r, p, q, fit, structure, errors = inputs()
        structure['eligible'] = False
        _, after = run_case(r, p, q, fit, structure, errors)
        self.assertEqual(after['confidence'], 'High')  # Independent general support exists.
        q = {n: {'status': 'unknown'} for n in q}
        _, after = run_case(r, p, q, fit, structure, errors)
        self.assertEqual(after['confidence'], 'Insufficient')
        self.assertTrue(all(t['action'] is None for t in after['targets'].values()))

    def test_high_requires_explainable_family_isolated_evidence(self):
        r, p, q, fit, structure, errors = inputs()
        q['V2']['sourceFamilies'].append(r['familyId'])
        _, after = run_case(r, p, q, fit, structure, errors)
        self.assertNotEqual(after['confidence'], 'High')
        self.assertFalse(after['evidence']['components']['IndependentModelSupport']['V2']['valid'])

    def test_v2_proxy_cannot_create_stable_evidence(self):
        r, p, q, fit, structure, errors = inputs()
        p['V1']['status'] = 'unavailable'
        p['V2']['stablePBProxy'] = 1000000
        _, after = run_case(r, p, q, fit, structure, errors)
        self.assertIsNone(after['targets']['stable']['action'])

    def test_medium_stable_bound_applies_even_without_executable_challenge(self):
        r, p, q, fit, structure, errors = inputs()
        q['V1'].update(status='supported', interval=[890000, 980000])
        q['V2'] = {'status': 'unknown'}
        before, after = run_case(r, p, q, fit, structure, errors)
        self.assertIsNotNone(before['targets']['stable']['action'])
        self.assertIsNone(before['targets']['pb_challenge']['action'])
        self.assertIsNone(after['targets']['stable']['action'])

    def test_medium_bound_preserves_core_stable_pb_gap(self):
        r, p, q, fit, structure, errors = inputs()
        q['V1']['status'] = 'supported'
        before, after = run_case(r, p, q, fit, structure, errors)
        gap = p['V1']['predictedPB'] - p['V1']['stableScoreEstimate']
        self.assertEqual(after['targets']['stable']['executableTarget'], q['V2']['interval'][0]-gap)
        self.assertLess(after['targets']['stable']['executableTarget'], before['targets']['stable']['executableTarget'])

    def test_simple_challenge_uses_empirical_error_not_fixed_score_bonus(self):
        args = challenge_inputs()
        before, after = run_case(*args)
        target = after['targets']['pb_challenge']['executableTarget']
        self.assertGreater(target, args[1]['V2']['predictedPB'])
        self.assertEqual(target, 991000)
        self.assertEqual(after['targets']['pb_challenge']['sourceModel'], 'V2')
        self.assertEqual(after['targets']['pb_challenge']['action']['actionability']['readiness'], 'reasonable_stretch')
        args[-1]['V2']['q75'] = .005
        _, smaller = run_case(*args)
        self.assertEqual(smaller['targets']['pb_challenge']['executableTarget'], 985500)

    def test_normal_word_alone_does_not_prove_technical_support(self):
        args = challenge_inputs(); args[3]['perModel']['V2']['audit']['familyCount'] = 1
        before, after = run_case(*args)
        self.assertEqual(before['targets']['pb_challenge']['executableTarget'], after['targets']['pb_challenge']['executableTarget'])
        self.assertFalse(after['acceptance']['challengeEvidence']['eligible'])

    def test_dense_structure_and_unknown_rhythm_do_not_receive_simple_uplift(self):
        args = challenge_inputs(); args[4]['eligible'] = False
        before, after = run_case(*args)
        self.assertEqual(before['targets']['pb_challenge']['executableTarget'], after['targets']['pb_challenge']['executableTarget'])

    def test_owner_accepted_valid_target_is_retained(self):
        before, after = run_case(*challenge_inputs(), owner_feedback=[{'verdict': 'accepted'}])
        self.assertEqual(before['targets']['pb_challenge']['executableTarget'], after['targets']['pb_challenge']['executableTarget'])
        self.assertTrue(after['acceptance']['ownerAcceptedTargetRetained'])

    def test_crossing_can_exceed_q75_with_independent_support(self):
        args = challenge_inputs()
        args[0]['cohort'] = dict(playerCount=100, effectiveSampleSize=80, q25=920000, q50=940000, q75=960000)
        _, after = run_case(*args)
        self.assertGreater(after['targets']['pb_challenge']['executableTarget'], 960000)
        self.assertTrue(after['cohort']['crossing']['challenge'])
        self.assertTrue(all(a['personalEvidenceSufficient'] for a in after['acceptance']['cohortAudit'] if a['crossesQ25ToQ75']))

    def test_crossing_unknown_technical_evidence_is_not_accepted(self):
        args = challenge_inputs()
        args[0]['cohort'] = dict(playerCount=100, effectiveSampleSize=80, q25=920000, q50=940000, q75=960000)
        args[3]['perModel']['V2']['audit']['familyCount'] = 1
        _, after = run_case(*args)
        self.assertTrue(all(t['action'] is None for t in after['targets'].values()))

    def test_original_inputs_remain_immutable(self):
        args = challenge_inputs(); snapshot = deepcopy(args)
        run_case(*args)
        self.assertEqual(args, snapshot)

    def test_structure_screen_uses_actual_subdivisions_and_training_envelope(self):
        limits = structure_limits([dict(maxBPM=180, localDensity=12, run16=30) for _ in range(10)])
        structure = dict(eligibleForProfile=True, exactSubdivisionCounts={'8': 100, '16': 90, '24': 1},
            features=dict(transition12To24=0, transition24To12=0, run24=2, run16=9, localDensity=8))
        self.assertTrue(simple_structure(structure, 150, limits)['eligible'])
        structure['features']['run24'] = 20
        self.assertFalse(simple_structure(structure, 150, limits)['eligible'])
        structure['features']['run24'] = 2
        self.assertFalse(simple_structure(structure, 220, limits)['eligible'])
        structure['exactSubdivisionCounts']['32'] = 1
        self.assertFalse(simple_structure(structure, 150, limits)['eligible'])
        del structure['exactSubdivisionCounts']['32']
        structure['exactSubdivisionCounts']['32/3'] = 4
        self.assertFalse(simple_structure(structure, 150, limits)['eligible'])


if __name__ == '__main__':
    unittest.main()
