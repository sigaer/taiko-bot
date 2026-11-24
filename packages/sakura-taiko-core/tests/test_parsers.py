from dataclasses import asdict
import json
from pathlib import Path
import unittest
from sakura_taiko_core.parser.tja import parse_tja_roll_metadata
from sakura_taiko_core.parser.hiroba import parse_profile, parse_score_detail, parse_score_list_page, parse_mypage_achievement
from sakura_taiko_core.parser.hiroba_score import score_detail_to_userdata_record, build_userdata
from sakura_taiko_core.score import from_legacy_score, to_legacy_score

class ParserTests(unittest.TestCase):
    def test_tja_exact_legacy_goldens(self):
        fixtures=json.loads((Path(__file__).parent/'fixtures/tja.json').read_text())
        for fixture in fixtures:
            with self.subTest(case=fixture['name']):
                self.assertEqual(parse_tja_roll_metadata(fixture['text'],**fixture['options']),fixture['expected'])

    def test_hiroba_exact_legacy_goldens(self):
        fixture=json.loads((Path(__file__).parent/'fixtures/hiroba.json').read_text())
        profile=parse_profile(fixture['profileHtml'])
        self.assertEqual(asdict(profile),fixture['profile'])
        detail=parse_score_detail(fixture['detailHtml'],'2',5)
        self.assertEqual(asdict(detail),fixture['detail'])
        self.assertEqual(parse_mypage_achievement(fixture['achievementHtml']),fixture['achievement'])
        refs=parse_score_list_page(fixture['listHtml'])
        self.assertEqual({k:{**asdict(v),'levels':sorted(v.levels),'crowns':{str(level):crown for level,crown in v.crowns.items()}} for k,v in refs.items()},fixture['refs'])
        record=score_detail_to_userdata_record(detail,captured_at=fixture['capturedAt'])
        self.assertEqual(record,fixture['record'])
        self.assertEqual(build_userdata(profile,[detail],captured_at=fixture['capturedAt']),fixture['userdata'])
        self.assertEqual(to_legacy_score(from_legacy_score(record,source='hiroba',captured_at=None)),record)
        self.assertIsNone(parse_score_detail('<div id="content">指定されたページは存在しません</div>','2',5))

    def test_parser_requires_host_clock_and_has_no_file_reader(self):
        import sakura_taiko_core.parser.tja as tja
        self.assertFalse(hasattr(tja,'read_tja_text'))
        with self.assertRaises(TypeError): score_detail_to_userdata_record(None)
