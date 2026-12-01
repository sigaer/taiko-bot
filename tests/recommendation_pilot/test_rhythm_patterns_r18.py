import unittest
from taiko_bot.recommendation_pilot.rhythm_patterns_r18 import extract_rhythm_patterns

def extract(body,notes=None):
    raw=('TITLE:Synthetic\nBPM:120\nOFFSET:1.5\nCOURSE:Edit\nLEVEL:10\n#START\n'+body+'\n#END\n').encode()
    if notes is None:notes=sum(c in '1234' for line in body.splitlines() if not line.startswith('#') for c in line)
    return extract_rhythm_patterns(raw,canonical_chart_id='song:1:course:5',expected_notes=notes,expected_level=10)

class RhythmTests(unittest.TestCase):
    def test_exact_subdivisions_mixed_transitions_and_positions(self):
        r=extract('1'*12+',\n'+'2'*24+',\n'+'1'*12+',\n'+'3'*16+',')
        self.assertEqual(r['status'],'available');self.assertEqual(r['noteCount'],64)
        self.assertEqual(r['summary']['transitions12To24'],1);self.assertEqual(r['summary']['transitions24To12'],1)
        self.assertIn('mixed_12_24',r['groups']);self.assertEqual(r['measureCount'],4)
        self.assertEqual(r['events'][12]['measure'],2);self.assertAlmostEqual(r['events'][12]['seconds'],2)
        self.assertAlmostEqual(r['events'][0]['audioSeconds'],-1.5);self.assertEqual(r['summary']['longestMixedNotes'],64)
    def test_bpm_inside_measure_changes_seconds_not_grid(self):
        r=extract('111111\n#BPMCHANGE 240\n111111,')
        self.assertEqual(r['summary']['intervalCounts']['12'],11)
        self.assertAlmostEqual(r['events'][6]['seconds'],1);self.assertAlmostEqual(r['measures'][0]['endSeconds'],1.5)
    def test_delay_breaks_run_records_position(self):
        r=extract('111111\n#DELAY 2\n111111,')
        self.assertEqual(r['summary']['longestContinuousNotes']['12'],6)
        self.assertIsNone(r['intervals'][5]['subdivision']);self.assertAlmostEqual(r['events'][6]['seconds'],3)
        self.assertEqual(r['timingCommands'][0]['slot'],6)
    def test_signature_empty_multiline_tail_command(self):
        r=extract('#MEASURE 3/4\n111111\n111,\n,\n#GOGOEND')
        self.assertEqual(r['status'],'available');self.assertEqual(r['measureCount'],2)
        self.assertEqual(r['summary']['intervalCounts']['12'],8);self.assertAlmostEqual(r['measures'][1]['endSeconds'],3)
    def test_unknown_branch_invalid_timing_and_metadata(self):
        for body in ('#BRANCHSTART p,50,80\n#M\n111,\n#BRANCHEND','#DELAY -1\n111,','#FOOBAR 5\n111,','111'):
            self.assertEqual(extract(body)['status'],'unknown',body)
        self.assertEqual(extract('111,',8)['reason'],'catalog_note_count_mismatch')
    def test_no_density_guess_and_repeats(self):
        self.assertEqual(extract('1000100010001000,')['groups'],[])
        self.assertTrue(extract(('10101100'*3+',\n')*2)['repeatedStructures'])
    def test_large_notes_once_long_notes_break(self):
        r=extract('334400000000,\n500000800000,\n112200000000,')
        self.assertEqual(r['noteCount'],8);self.assertIsNone(r['intervals'][3]['subdivision'])
