"""Synthetic notation tests; no chart library reads."""
import unittest
from hashlib import sha256

from taiko_bot.recommendation_pilot.technical_features_r13 import extract_features, FEATURES, VERSION


def source(body, extra='', bpm='120'):
    return f'TITLE:Synthetic\nBPM:{bpm}\nCOURSE:Oni\nLEVEL:9\n#START\n{body}\n#END\n{extra}'.encode()


def extract(raw, notes, **kwargs):
    return extract_features(raw, canonical_chart_id='song:1:course:4', course='Oni',
                            expected_level=9, expected_notes=notes, **kwargs)


class TechnicalFeaturesTests(unittest.TestCase):
    def test_one_second_peak_is_not_bar_average_or_hand_speed(self):
        feature=extract(source('1111111100000000,'),8)['features']['local_density']['value']
        self.assertEqual(feature['maxBarNotesPerSecond'],4)
        self.assertEqual(feature['peakOneSecondWindow']['notesPerSecond'],8)
        self.assertEqual(feature['peakOneSecondWindow']['endSeconds']-feature['peakOneSecondWindow']['startSeconds'],1)

    def test_all_features_bind_exact_source_course_and_extractor(self):
        raw = source('1111222212121212,')
        result = extract(raw, 16)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(set(result['features']), set(FEATURES))
        for feature in result['features'].values():
            self.assertEqual(feature['sourceHash'], sha256(raw).hexdigest())
            self.assertEqual(feature['canonicalChartId'], 'song:1:course:4')
            self.assertEqual(feature['chartRevision'], result['binding']['chartRevision'])
            self.assertEqual(feature['extractorVersion'], VERSION)
            self.assertTrue(feature['coverage'])
            self.assertIn('not-personal-training-benefit', feature['limitations'])
        self.assertNotEqual(extract(raw + b'\n', 16)['binding']['sourceHash'], result['binding']['sourceHash'])

    def test_literal_patterns_and_strict_grid_have_distinct_meanings(self):
        result = extract(source('1111222212121212,'), 16)
        grid = result['features']['grid_runs']['value']['16']
        self.assertEqual(grid['longestRun'], 16)
        self.assertEqual(grid['longestSameColor'], 4)
        self.assertEqual(grid['longestAlternation'], 9)
        self.assertEqual(grid['longestMixedRun'], 16)
        self.assertGreater(grid['repeatedMotifs']['ox'], 0)
        self.assertEqual(result['features']['grid_runs']['value']['24']['longestRun'], 0)

    def test_12_and_24_subdivision_runs_and_bar_boundary_break(self):
        result = extract(source('121212121212,\n121212121212121212121212,'), 36)
        grids = result['features']['grid_runs']['value']
        self.assertEqual(grids['12']['longestRun'], 12)
        self.assertEqual(grids['24']['longestRun'], 24)
        self.assertEqual(grids['24']['barsWithRuns'], 1)

    def test_timeline_mid_bar_bpm_change_and_delay(self):
        result = extract(source('12\n#BPMCHANGE 240\n12,\n#DELAY 0.5\n12,'), 6)
        time = result['features']['tempo_timeline']
        self.assertEqual(time['status'], 'available')
        self.assertAlmostEqual(time['value']['changes'][1]['seconds'], 1.0)
        self.assertAlmostEqual(time['value']['durationSeconds'], 3.0)
        bars = result['features']['local_density']['value']['bars']
        self.assertAlmostEqual(bars[0]['endSeconds'], 1.5)
        self.assertAlmostEqual(bars[1]['notesPerSecond'], 2 / 1.5)

    def test_measure_empty_bar_and_comments_reuse_core(self):
        result = extract(source('#MEASURE 4/4\n1212, // comment\n,\n12,12,'), 8)
        self.assertEqual(result['barCount'], 4)
        self.assertEqual(result['features']['tempo_timeline']['status'], 'available')
        self.assertAlmostEqual(result['features']['tempo_timeline']['value']['durationSeconds'], 8)
        self.assertEqual(result['features']['local_density']['value']['bars'][1]['hitCount'], 0)

    def test_sustained_load_is_not_physical_or_skill_estimate(self):
        result = extract(source('1212121212121212,\n1212121212121212,\n1000000000000000,'), 33)
        load = result['features']['sustained_load']
        self.assertEqual(load['value']['longestSeconds'], 4)
        self.assertEqual(load['value']['thresholdNotesPerSecond'], 8)
        self.assertAlmostEqual(load['value']['denseDurationFraction'], 2 / 3)
        self.assertIn('notation-load-not-physical-stamina', load['limitations'])

    def test_special_notes_are_symbols_not_roll_hit_predictions(self):
        result = extract(source('1234567890000000,'), 4)
        special = result['features']['special_notes']['value']
        self.assertEqual(special['symbolCounts'], {ch: 1 for ch in '3456789'})
        self.assertIsNone(special['rollHitCount'])
        self.assertEqual(special['specialGameplaySemantics'], 'unknown')
        self.assertEqual(result['features']['local_density']['value']['meanNotesPerSecond'], 2)
        self.assertEqual(result['features']['grid_runs']['value']['16']['longestRun'], 2)

    def test_branch_in_other_course_does_not_contaminate_selected_course(self):
        extra = 'COURSE:Hard\nLEVEL:7\n#START\n#BRANCHSTART p,50,80\n12,\n#END'
        result = extract(source('12,', extra), 2)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['features']['branch_semantics']['value']['branchPresent'], False)
        result = extract(source('#BRANCHSTART p,50,80\n12,'), 2)
        self.assertEqual(result['status'], 'unknown')
        self.assertTrue(all(f['status'] == 'unknown' for f in result['features'].values()))
        for command in ('#BRANCHEND', '#N', '#LEVELHOLD'):
            self.assertEqual(extract(source(command + '\n12,'), 2)['status'], 'unknown')

    def test_unknown_commands_abstain_timing_without_fabrication(self):
        for command in ('#JPOSSCROLL 1 2 3', '#BMSCROLL', '#DELAY -1', '#BPMCHANGE NaN',
                        '#MEASURE nonsense'):
            with self.subTest(command=command):
                result = extract(source(command + '\n12,'), 2)
                self.assertEqual(result['features']['tempo_timeline']['status'], 'unknown')
                self.assertIsNone(result['features']['local_density']['value'])

    def test_metadata_mismatch_duplicate_course_and_ambiguous_start_abstain(self):
        inputs = [source('12,'), source('12,', 'COURSE:Oni\nLEVEL:9\n#START\n12,\n#END'),
                  source('#START\n12,'), source('12A,'), source('12')]
        for raw in inputs:
            with self.subTest(raw=raw):
                result = extract(raw, 99)
                self.assertEqual(result['status'], 'unknown')
                self.assertTrue(all(f['value'] is None for f in result['features'].values()))
        result = extract_features(source('12,'), canonical_chart_id='song:1:course:5',
                                  course='Oni', expected_level=9, expected_notes=2)
        self.assertEqual(result['reason'], 'canonical_course_mismatch')

    def test_revision_and_source_change_with_exact_bytes_but_not_other_fields(self):
        a = extract(source('12,'), 2)
        b = extract(source('12, // attribution'), 2)
        self.assertNotEqual(a['binding']['chartRevision'], b['binding']['chartRevision'])
        self.assertEqual(a['features']['grid_runs']['value'], b['features']['grid_runs']['value'])

    def test_mid_bar_measure_rejected_by_timing(self):
        result = extract(source('12\n#MEASURE 3/4\n12,'), 4)
        self.assertEqual(result['features']['tempo_timeline']['status'], 'unknown')

    def test_source_measure_before_first_bar_corrects_adapter_without_mutating_core(self):
        from taiko_bot.recommendation_pilot.training_value import select_unbranched_section
        raw = source('#MEASURE 3/4\n121212121212,')
        core = select_unbranched_section(raw.decode(), 'Oni')
        self.assertEqual((core.bars[0].measure_a, core.bars[0].measure_b), (4, 4))
        result = extract(raw, 12)
        timeline = result['features']['tempo_timeline']
        self.assertEqual(timeline['status'], 'available')
        self.assertAlmostEqual(timeline['value']['durationSeconds'], 1.5)
        self.assertEqual(timeline['value']['coreMeasureMetadataDifferenceBars'], [1])
        self.assertEqual(result['features']['grid_runs']['value']['16']['longestRun'], 12)
        self.assertEqual(result['features']['grid_runs']['value']['12']['longestRun'], 0)
        after = select_unbranched_section(raw.decode(), 'Oni')
        self.assertEqual(core, after)

    def test_source_measure_changes_between_bars_2_4_then_4_4(self):
        result = extract(source('#MEASURE 2/4\n12121212,\n#MEASURE 4/4\n1212121212121212,'), 24)
        timeline = result['features']['tempo_timeline']
        self.assertEqual(timeline['status'], 'available')
        self.assertAlmostEqual(timeline['value']['durationSeconds'], 3.0)
        self.assertEqual(timeline['value']['coreMeasureMetadataDifferenceBars'], [1, 2])
        bars = result['features']['local_density']['value']['bars']
        self.assertEqual([(b['measureNumerator'], b['measureDenominator']) for b in bars], [(2, 4), (4, 4)])
        self.assertEqual([b['notesPerSecond'] for b in bars], [8, 8])
        grid = result['features']['grid_runs']['value']['16']
        self.assertEqual([b['longestRun'] for b in grid['bars']], [8, 16])
        self.assertEqual(result['features']['sustained_load']['value']['longestSeconds'], 3)

    def test_unverified_timing_never_uses_stale_core_measures_for_grid(self):
        result = extract(source('#MEASURE 2/4\n#BMSCROLL\n12121212,'), 8)
        self.assertEqual(result['features']['grid_runs']['status'], 'unknown')
        self.assertIn('source-measures-unverified', result['features']['grid_runs']['limitations'])


if __name__ == '__main__':
    unittest.main()
