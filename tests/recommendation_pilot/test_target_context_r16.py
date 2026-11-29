from copy import deepcopy
from datetime import timedelta
import unittest

from taiko_bot.recommendation_pilot.actionability import target_hash
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.target_context_r16 import assess_target
from test_cohort_models_r14 import fixture


def inputs(target=950000):
    row, context, cohort, now = fixture()
    row['target_score'] = target
    context['action']['target_score'] = target
    context['action']['targetHash'] = target_hash(context['action'])
    context['candidateSha256'] = digest(row)
    return row, context, cohort, now


class TargetContextTests(unittest.TestCase):
    def test_reference_is_continuous_and_not_a_personal_label(self):
        row, context, cohort, now = inputs()
        before = deepcopy((row, context, cohort))
        out = assess_target(row, cohort, as_of=now)
        self.assertEqual(out['signedGap'], 50000)
        self.assertAlmostEqual(out['relativeGap'], 50000/900000)
        self.assertAlmostEqual(out['gapIqr'], 50000/30000)
        self.assertEqual(out['currentPosition']['medianOffset'], -20000)
        self.assertEqual(out['targetPosition']['band'], 'above_q75')
        self.assertEqual(out['personalAssessment'], 'unknown')
        self.assertIsNone(out['successProbability'])
        self.assertIsNone(out['calibration'])
        self.assertEqual((row, context, cohort), before)

    def test_high_target_can_probe_valid_prediction_and_propose_daily_step(self):
        row, context, cohort, now = inputs(1000000)
        out = assess_target(row, cohort, context, as_of=now)
        self.assertEqual(out['personalAssessment'], 'too_high')
        self.assertEqual(out['calibration']['suggestedTargetScore'], 960000)
        self.assertEqual(out['calibration']['direction'], 'lower')
        self.assertEqual(out['calibration']['actionability']['readiness'], 'ready_now')
        self.assertEqual(row['target_score'], 1000000)
        self.assertEqual(out['originalTargetScore'], 1000000)

    def test_low_target_uses_explicit_small_step_policy_not_q50(self):
        row, context, cohort, now = inputs(901000)
        out = assess_target(row, cohort, context, as_of=now)
        self.assertEqual(out['personalAssessment'], 'too_low')
        self.assertEqual(out['calibration']['direction'], 'higher')
        self.assertEqual(out['calibration']['suggestedTargetScore'], 960000)
        self.assertNotEqual(out['calibration']['suggestedTargetScore'], cohort['distribution']['q50'])
        self.assertIn('quarter', out['personalAssessmentPolicy'])

    def test_normal_daily_and_bounded_stretch_are_reasonable(self):
        for target, level in ((915000, 'daily'), (950000, 'daily'),
                              (960000, 'daily'), (979200, 'stretch')):
            row, context, cohort, now = inputs(target)
            with self.subTest(target=target):
                out = assess_target(row, cohort, context, as_of=now)
                self.assertEqual(out['personalAssessment'], 'reasonable')
                self.assertEqual(out['goalLevel'], level)
                self.assertIsNone(out['calibration'])

    def test_no_cohort_or_different_revision_does_not_block_personal_evidence(self):
        row, context, cohort, now = inputs(1000000)
        cohort['provenance']['chartRevision'] = 'agent-original-different'
        for reference in (None, cohort):
            out = assess_target(row, reference, context, as_of=now)
            self.assertEqual(out['personalAssessment'], 'too_high')
            self.assertEqual(out['calibration']['suggestedTargetScore'], 960000)
        self.assertEqual(assess_target(row, None, context, as_of=now)['targetPosition']['band'], 'unknown')

    def test_stale_incomplete_unregistered_and_invalid_scopes_remain_unknown(self):
        row, context, cohort, now = inputs(1000000)
        changes = [
            lambda c: c['evidence']['prediction'].update(featureCutoff=(now-timedelta(days=31)).isoformat()),
            lambda c: c['evidence']['prediction'].update(modelVersion='unknown'),
            lambda c: c['evidence']['prediction'].update(pbNeighborCount=None),
            lambda c: c['evidence']['scope'].update(sourceHash='other'),
            lambda c: c['evidence']['estimate'].update(currentBestScore=899000),
            lambda c: c['evidence'].update(targetSupported=False),
            lambda c: c.update(candidateSha256='other'),
            lambda c: c['action'].update(targetHash='other'),
        ]
        for change in changes:
            bad = deepcopy(context)
            change(bad)
            out = assess_target(row, cohort, bad, as_of=now)
            self.assertEqual(out['personalAssessment'], 'unknown')
            self.assertIsNone(out['calibration'])

    def test_candidate_source_and_pb_are_bound_independently_of_context_self_scope(self):
        row, context, cohort, now = inputs(1000000)
        row['sourceHash'] = 'different-source'
        context['candidateSha256'] = digest(row)
        out = assess_target(row, cohort, context, as_of=now)
        self.assertEqual(out['personalReasonCodes'], ['PERSONAL_SCOPE_MISMATCH'])

    def test_crown_missing_target_and_completed_target_never_calibrated(self):
        for update in (dict(target_key='full_combo'), dict(target_score=None),
                       dict(target_score=900000), dict(is_unplayed=True)):
            row, context, cohort, now = inputs()
            row.update(update)
            context['action']['target_score'] = row['target_score']
            context['action']['targetHash'] = target_hash(context['action'])
            context['candidateSha256'] = digest(row)
            out = assess_target(row, cohort, context, as_of=now)
            self.assertEqual(out['personalAssessment'], 'unknown')
            self.assertIsNone(out['calibration'])
            if update.get('target_score') == 900000:
                self.assertTrue(out['targetAchieved'])

    def test_zero_iqr_and_missing_pb_do_not_create_pseudo_probability(self):
        row, context, cohort, now = inputs()
        cohort['distribution'].update(q25=930000, q50=930000, q75=930000)
        out = assess_target(row, cohort, as_of=now)
        self.assertIsNone(out['gapIqr'])
        self.assertIsNone(out['targetPosition']['iqrCoordinate'])
        row['score'] = None
        out = assess_target(row, cohort, as_of=now)
        self.assertIsNone(out['signedGap'])
        self.assertIsNone(out['relativeGap'])

    def test_all_supplied_b4_scope_fields_are_checked_against_candidate(self):
        row, context, cohort, now = inputs(1000000)
        for key in context['evidence']['scope']:
            changed = dict(row, **{key: 'different-value'})
            bound = dict(context, candidateSha256=digest(changed))
            with self.subTest(key=key):
                out = assess_target(changed, cohort, bound, as_of=now)
                self.assertEqual(out['personalAssessment'], 'unknown')
                self.assertIsNone(out['calibration'])
