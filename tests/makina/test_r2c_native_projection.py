"""Narrower row reads must preserve raw identity, all metrics and ambiguity."""
from itertools import product
from types import MappingProxyType
import unittest

from da2.slim.score import METRICS, document_from_state
from taiko_bot.makina.native import _chart_identities
from taiko_bot.makina.native_rows import ChartRows
from taiko_bot.portfolio.crown import _count
from taiko_bot.portfolio.outcomes import row_chart_id


class NativeProjection(unittest.TestCase):
    def test_native_integers_and_legacy_mappings_share_the_same_chart_key(self):
        fields = (None, -1, 0, 1, 4, 5, 100032, True, False, 2.0, '', '03', '３', ' 4', 'x')
        for song, course, mapper, field in product(fields, fields, (dict, MappingProxyType), ('song_no', 'song_id')):
            row = mapper({field: song, 'level': course})
            number, level = _count(row, field), _count(row, 'level')
            expected = f'song:{number}:course:{level}' if number and level else None
            self.assertEqual(row_chart_id(row), expected, row)
        self.assertIsNone(row_chart_id(dict(song_no=None, song_id=1, level=4)))
        self.assertIsNone(row_chart_id([5, 4]))

    def test_mixed_aliases_and_collisions_do_not_hide_a_disputed_chart(self):
        doc = dict(songs=[dict(song_no=10, level=4), dict(song_no=20, level='04'),
                          dict(song_no=21, level=4, song_id=22), dict(song_no='23', level=' 5 '),
                          dict(song_no=24, level=2, side='double'), dict(song_no=25, level=2, _duplicate_chart=True),
                          dict(song_no=26, level=3), dict(song_no=26, level=3),
                          dict(song_id=27, level=1), dict(song_no=28, level=-1)])
        duplicates, raw = _chart_identities(doc, {10: 20, 23: 123})
        self.assertEqual(duplicates, {'song:20:course:4', 'song:21:course:4', 'song:22:course:4',
                                      'song:24:course:2', 'song:25:course:2', 'song:26:course:3'})
        self.assertEqual(raw, {'song:123:course:5': 'song:23:course:5', 'song:27:course:1': 'song:27:course:1'})
        self.assertEqual(ChartRows(doc).positions['song:26:course:3'], (6, 7))

    def test_streamed_rows_keep_nulls_side_and_metrics_in_order(self):
        meta = dict(source='wahlap', source_account='synthetic')
        extra = dict(current_present=True, root={'other': 'kept'}, profile={}, meta=meta,
                     achievement=None, dojo={'data': []})
        values = (860000, 307, 200, 7, 209, None, 5, 81, 69, 5, 1)
        expected = dict(high_score=860000, good_cnt=307, ok_cnt=200, ng_cnt=7, combo_cnt=209, pound_cnt=None,
                        best_score_rank=5, stage_cnt=81, clear_cnt=69, full_combo_cnt=5, dondaful_combo_cnt=1)
        self.assertEqual(tuple(expected), METRICS)
        rows = iter([(42, 4, 'single', *values, None), (42, 5, 'right', *values, {'_duplicate_chart': True})])
        self.assertEqual(document_from_state(extra, rows),
                         dict(_meta=meta, other='kept', profile={}, achievement=None, dojo={'data': []}, songs=[
                             dict(song_no=42, level=4, **expected),
                             dict(song_no=42, level=5, side='right', _duplicate_chart=True, **expected)]))
        with self.assertRaises(ValueError):
            document_from_state(extra, [(1, 1, 'single', *values[:-1], {})])
