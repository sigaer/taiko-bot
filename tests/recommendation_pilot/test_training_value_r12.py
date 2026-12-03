"""Synthetic tests only: scoped owner evidence and actual parser observations."""
import copy
import unittest

from taiko_bot.recommendation_pilot.training_value import evaluate_training, observations_from_section, select_unbranched_section


def context(**labels):
    scope = dict(canonicalChartId='song:test:course:4', caseId='synthetic-case',
                 exactReviewKey='exposure', scoreRevision='score-rev', catalogRevision='catalog-rev')
    return dict(scope=scope, feedback=dict(scope=copy.deepcopy(scope),
                evidenceRef='synthetic-feedback', **labels), trainingDimension='stamina')


def section_fixture():
    from sakura_taiko_core.parser.chart_analysis import parse_tja_multi
    _, sections = parse_tja_multi('TITLE:Synthetic\nBPM:180\nCOURSE:Oni\nLEVEL:9\n#START\n'
                                  '121212000000000000000000,\n100000000000000000000000,\n#END\n')
    binding = dict(canonicalChartId='song:test:course:4', chartRevision='chart-rev',
                   sourceHash='source-hash', singleUnbranchedCourseVerified=True, course='Oni')
    return sections[0], binding


class TrainingValueTests(unittest.TestCase):
    def test_bounded_course_selection_preserves_comments_and_empty_bars(self):
        text='TITLE:Synthetic\nBPM:180\nCOURSE:Oni\nLEVEL:9\n#START\n1200, // bar 1\n,\n0012,1200,\n#END\nCOURSE:Hard\nLEVEL:7\n#START\n#BRANCHSTART p,50,80\n12,\n#END'
        section=select_unbranched_section(text,'Oni')
        self.assertEqual([bar.raw_digits for bar in section.bars],['1200','0','0012','1200'])
        with self.assertRaises(ValueError): select_unbranched_section(text,'Hard')
        with self.assertRaises(ValueError): select_unbranched_section(text.replace('1200, // bar 1','12A0,'),'Oni')

    def test_missing_values_and_sixdims_never_invent_training_or_technique(self):
        result = evaluate_training(dict(bpm=300, sixDimensions={'stamina': 20}))
        for key in ('trainingValue', 'technicalFit', 'progressPotential'):
            self.assertEqual(result[key]['status'], 'unknown')
        self.assertEqual(evaluate_training(context(training_value={'value': None}))['trainingValue']['status'], 'unknown')

    def test_owner_labels_cannot_escape_original_exposure(self):
        for key in ('canonicalChartId', 'caseId', 'exactReviewKey', 'scoreRevision', 'catalogRevision'):
            with self.subTest(key=key):
                sample = context(training_value={'value': 'insufficient'})
                sample['feedback']['scope'][key] = 'different'
                self.assertEqual(evaluate_training(sample)['trainingValue']['status'], 'unknown')

    def test_insufficient_stimulus_and_missing_prerequisite_are_distinct_vetoes(self):
        sample = context(training_value={'value': 'insufficient'},
                         technical_mismatch={'value': 'prerequisite_missing'})
        result = evaluate_training(sample)
        self.assertEqual(result['trainingValue']['status'], 'blocked')
        self.assertEqual(result['technicalFit']['status'], 'blocked')
        self.assertNotEqual(result['trainingValue']['reasonCodes'], result['technicalFit']['reasonCodes'])
        self.assertEqual(result['trainingValue']['evidenceRefs'], ['synthetic-feedback'])

    def test_interest_and_success_do_not_imply_training_value(self):
        sample = context(interest={'value': 'try'}, plausibility={'value': 'reasonable'})
        sample.update(currentPB=900000, targetScore=850000)
        result = evaluate_training(sample)
        self.assertEqual(result['trainingValue']['status'], 'unknown')
        self.assertEqual(result['technicalFit']['status'], 'unknown')
        self.assertEqual(result['progressPotential']['reasonCodes'], ['TARGET_ALREADY_ACHIEVED'])

    def test_positive_training_opinion_does_not_fill_technical_prerequisites(self):
        result = evaluate_training(context(training_value={'value': 'suitable'}))
        self.assertEqual(result['trainingValue']['status'], 'supported')
        self.assertEqual(result['technicalFit']['status'], 'unknown')

    def test_dimension_mismatch_and_local_difficulty_are_not_global_chart_facts(self):
        mismatch = evaluate_training(context(technical_mismatch={'value': 'dimension_mismatch'}))
        self.assertEqual(mismatch['trainingValue']['status'], 'limited')
        local = evaluate_training(context(technical_mismatch={'value': 'concentrated_difficulty'}))
        self.assertEqual(local['technicalFit']['status'], 'limited')
        self.assertEqual(local['trainingValue']['status'], 'unknown')

    def test_alternative_dimension_is_suggestion_not_relabeling(self):
        sample = context(training_value={'value': 'alternative_dimension', 'suggestedDimensions': ['stamina', 'complex']},
                         technical_mismatch={'value': 'dimension_mismatch'})
        before = copy.deepcopy(sample)
        result = evaluate_training(sample)
        self.assertEqual(result['trainingValue']['status'], 'limited')
        self.assertEqual(result['trainingValue']['suggestedDimensions'], ['stamina', 'complex'])
        self.assertEqual(result['trainingValue']['reasonCodes'],
                         ['OWNER_ALTERNATIVE_TRAINING_DIMENSION', 'TRAINING_DIMENSION_NOT_SUPPORTED'])
        self.assertEqual(sample, before)

    def test_existing_parser_exposes_local_24th_run_without_guessing_hand_technique(self):
        section, binding = section_fixture()
        result = observations_from_section(section, binding)
        grid = result['grids']['24']
        self.assertEqual(grid['barsWithRuns'], 1)
        self.assertEqual(grid['longestWithinBarRun'], 6)
        self.assertEqual(grid['largestBarShare'], 1)
        self.assertEqual(grid['bars'][0]['colorChanges'], 5)
        self.assertEqual(result['coverage'], 'partial-small-notes-within-bars')
        sample = context()
        sample.update(structure=result, chartBinding=binding)
        evaluation = evaluate_training(sample)
        self.assertEqual(evaluation['structureObservations'], result)
        self.assertEqual(evaluation['technicalFit']['status'], 'unknown')
        self.assertEqual(evaluation['trainingValue']['status'], 'unknown')
        sample['chartBinding'] = {**binding, 'chartRevision': 'new'}
        self.assertIsNone(evaluate_training(sample)['structureObservations'])

    def test_section_requires_explicit_course_and_branch_binding(self):
        section, binding = section_fixture()
        for field in ('course', 'sourceHash', 'chartRevision', 'singleUnbranchedCourseVerified'):
            with self.subTest(field=field):
                incomplete = {key: value for key, value in binding.items() if key != field}
                with self.assertRaises(ValueError):
                    observations_from_section(section, incomplete)

    def test_unplayed_or_invalid_inputs_do_not_create_progress(self):
        for pb, target in ((None, 800000), (700000, None), (float('nan'), 800000), (True, 800000)):
            with self.subTest(pb=pb, target=target):
                self.assertEqual(evaluate_training(dict(currentPB=pb, targetScore=target))['progressPotential']['status'], 'unknown')

    def test_numerical_headroom_does_not_claim_reachability(self):
        result = evaluate_training(dict(currentPB=700000, targetScore=810000))['progressPotential']
        self.assertEqual(result['status'], 'limited')
        self.assertEqual(result['gap'], 110000)

    def test_analytic_top20_ceiling_is_not_a_physical_training_veto(self):
        sample = context(training_value={'value': 'suitable'})
        sample['dimensionProgress'] = dict(scope=copy.deepcopy(sample['scope']), dimension='stamina',
            maximumAttainableValue=5.0, currentTop20Cutoff=5.0, evidenceRef='core-v1-ceiling:synthetic')
        result = evaluate_training(sample)
        self.assertEqual(result['progressPotential']['reasonCodes'], ['DIMENSION_TOP20_SATURATED'])
        self.assertEqual(result['trainingValue']['status'], 'supported')
        self.assertEqual(result['technicalFit']['status'], 'unknown')
        for change in ({'dimension': 'speed'}, {'scope': {}}, {'evidenceRef': ''},
                       {'maximumAttainableValue': float('nan')}, {'maximumAttainableValue': 5.1}):
            with self.subTest(change=change):
                altered = copy.deepcopy(sample)
                altered['dimensionProgress'].update(change)
                self.assertEqual(evaluate_training(altered)['progressPotential']['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
