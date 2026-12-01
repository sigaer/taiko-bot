import unittest
from taiko_bot.portfolio.cn_shelf import offered_stars


class CNShelfTest(unittest.TestCase):
    def test_only_confirmed_current_cn_levels(self):
        raw = [dict(id=1, shelf_status=0, level_1=4, level_2='7', level_3=0, level_4='-', level_5=None),
               dict(id=2, shelf_status=1, level_4=8), dict(id=3, shelf_status='2', level_4=9),
               dict(id=4, shelf_status=0, level_4=9), dict(id=5, shelf_status=0, level_4=9)]
        merged = [dict(raw[0],level_3=8), dict(raw[1],shelf_status=0),
                  dict(raw[2],shelf_status=0), dict(raw[3],shelf_status=2)]
        self.assertEqual({'song:1:course:1':4, 'song:1:course:2':7}, offered_stars(merged, raw))

    def test_ambiguous_raw_id_rejected(self):
        row = dict(id='005', shelf_status=0, level_4=8)
        with self.assertRaises(ValueError):
            offered_stars([row], [row, dict(row,id=5)])
