"""R1.1 paired evidence and review integrity, without invented outcome labels."""
import unittest

from evaluate_r11 import build_report, digest, identity, priority_pages, MODELS
from taiko_bot.recommendation_pilot.actionability import compose_priority


class EvaluationR11Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = build_report()
        cls.cases = cls.report['syntheticBoundaries']['cases']

    def test_thirty_distinct_complete_cases_and_exact_review_keys(self):
        self.assertFalse(self.report['syntheticBoundaries']['ownerReviewRequired'])
        self.assertEqual(self.report['syntheticBoundaries']['status'], 'automated-boundary-tests')
        self.assertEqual(len(self.cases), 30)
        self.assertEqual(len({case['caseId'] for case in self.cases}), 30)
        self.assertEqual(len({case['inputSha256'] for case in self.cases}), 30)
        ratings = {}
        for case in self.cases:
            ratings.setdefault(case['ratingLevel'], []).append(case['achievedRating'])
            self.assertEqual(digest(case['input']), case['inputSha256'])
            self.assertEqual(set(case['outputs']), set(MODELS))
            self.assertEqual(case['review']['status'], 'not-applicable-synthetic')
            self.assertTrue(all(v is None for v in case['review']['judgments'].values()))
            self.assertEqual(case['exposureSha256'], digest(case['priorityExposure']))
            self.assertEqual(case['exactReviewKey'], digest(dict(inputSha256=case['inputSha256'], outputSha256=case['outputSha256'], exposureSha256=case['exposureSha256'])))
            for model, output in case['outputs'].items():
                self.assertEqual(digest(output), case['outputSha256'][model])
        self.assertLess(max(ratings['low']), min(ratings['mid']))
        self.assertLess(max(ratings['mid']), min(ratings['high']))

    def test_original_inputs_and_exact_fallback_remain_unchanged(self):
        fallback = {'small-cohort', 'revision-mismatch', 'stale-prediction', 'specialty-no-evaluator'}
        for case in self.cases:
            baseline = case['input']['originalRows']
            self.assertEqual(case['outputs']['M0'], baseline)
            for model, output in case['outputs'].items():
                self.assertEqual({identity(r) for r in output}, {identity(r) for r in baseline})
                if case['scenario'] in fallback:
                    self.assertEqual(output, baseline, (case['caseId'], model))

    def test_calibration_changes_suggested_action_not_formal_target(self):
        calibrated = []
        for case in self.cases:
            originals = {identity(r): r for r in case['outputs']['M0']}
            for row in case['outputs']['M3']:
                self.assertEqual(row.get('target_score'), originals[identity(row)].get('target_score'))
                if 'suggestedTargetScore' in row:
                    self.assertGreater(row['suggestedTargetScore'], row['score'])
                    self.assertEqual(row['suggestedTargetScore'], row['action']['target_score'])
                    self.assertEqual(row['actionability']['readiness'], 'ready_now')
                    calibrated.append((case, row))
        self.assertTrue(any(case['scenario'] == 'high-target' for case, _ in calibrated))

    def test_metrics_keep_proxy_and_human_claims_separate(self):
        summary = self.report['comparison']
        self.assertEqual(summary['realOwnerReviewsReused'], 0)
        self.assertEqual(summary['previouslyReviewedCasesNotResubmitted'], 185)
        self.assertFalse(summary['realAgentArtifactUsed'])
        self.assertEqual(set(summary['aggregate']['M0']['typeCounts']),
                         {'synthetic-score', 'fc', 'speed', 'discovery', 'challenge'})
        positive = 0
        for case in summary['comparisons']:
            for metrics in case['models'].values():
                for name in ('MAE', 'medianAE', 'precisionAtK', 'ndcgAtK',
                             'humanHighTargetRatio', 'humanLowTargetRatio',
                             'humanPlausibility', 'actualAcceptanceRate'):
                    self.assertIsNone(metrics[name])
                self.assertEqual(metrics['duplicateRate'], 0)
                self.assertEqual(metrics['candidateCoverage'], 1)
                if metrics['priorityCount']:
                    self.assertGreaterEqual(metrics['priorityReadyRatio'], .5)
                positive += metrics['effectiveCohortCoverage'] > 0
        self.assertGreater(positive, 0)

    def test_each_actual_bot_page_meets_gate_and_standalone_stretch_is_excluded(self):
        isolated_stretch = 0
        for case in self.cases:
            for model, rows in case['outputs'].items():
                pages = priority_pages(rows)
                exposure = case['priorityExposure'][model]
                for page_index, page in enumerate(pages):
                    visible = rows[page_index * 5:(page_index + 1) * 5]
                    self.assertEqual(page, compose_priority(visible, limit=5))
                    ready = sum(r['actionability']['readiness'] == 'ready_now' for r in page)
                    self.assertGreaterEqual(2 * ready, len(page))
                    self.assertEqual(exposure[page_index]['canonicalChartIds'], [identity(r) for r in page])
                    if len(visible) == 1 and visible[0].get('actionability', {}).get('readiness') == 'reasonable_stretch':
                        isolated_stretch += 1
                        self.assertEqual(page, [])
        self.assertGreater(isolated_stretch, 0)

    def test_repeat_is_deterministic(self):
        again = build_report()
        self.assertEqual(digest(self.report), digest(again))
