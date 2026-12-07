"""Public exploration admission never borrows a lower course to fill a page."""
from datetime import datetime, timezone
from unittest import TestCase

from taiko_bot.portfolio.contracts import ChartContext
from taiko_bot.portfolio.r3_facts import project
from taiko_bot.portfolio.r3_special import _explore

HASH = '1' * 64


def explore(rows, *, broken=(), source='wahlap', meta=None, bars=None):
    current = dict(songs=rows, _meta=meta or dict(source=source, source_account='p'))
    normalized, conflicts, _ = project(current, 'p', datetime(2026, 12, 7, tzinfo=timezone.utc))
    index, charts = {}, {}
    for course in range(1, 6):
        for i in range(1, 9):
            cid = f'song:{i}:course:{course}'
            row = normalized.get(cid, {})
            charts[cid] = ChartContext(cid, f'family:{i}', '合成谱面', course, 2,
                                       row.get('high_score'), row, {})
            index[cid] = dict(id=cid, notes=20, sourceHash=HASH,
                timing=dict(notes=20, sourceHash='broken' if cid in broken else HASH,
                            practiceBars=(bars or {}).get(i, 5), whole=dict(peak4sHz=2, stable=.6)))
    current.update(_r3InputRows=len(rows), songs=list(normalized.values()))
    return _explore(charts, index, current, conflicts), index


def score(course, song=1, **changes):
    return dict(dict(song_no=song, level=course, high_score=600000, stage_cnt=1), **changes)


class FoundationCourseTests(TestCase):
    def test_empty_player_keeps_original_public_pool_order(self):
        actions, _ = explore([], bars={2:100, 4:90})
        self.assertEqual([a['chart_id'] for a in actions], [f'song:{i}:course:1' for i in range(1,9)])

    def test_ten_owner_cases(self):
        cases = [([score(1)], 1), ([score(1), score(2)], 2),
                 ([score(1, i) for i in range(1, 7)] + [score(2, i) for i in range(1, 6)] + [score(3)], 3),
                 ([score(3, i) for i in range(1, 7)] + [score(4)], 4),
                 ([score(5)], 5), ([score(3)], 3),
                 ([score(2), score(3, stage_cnt=0)], 2),
                 ([score(2), score(3, high_score=-1)], 2),
                 ([], 1), ([score(1)] * 500 + [score(3)] * 100, 3)]
        for rows, highest in cases:
            with self.subTest(rows=len(rows), highest=highest):
                actions, _ = explore(rows)
                self.assertTrue(actions)
                self.assertEqual({a['course'] for a in actions}, {highest})
                self.assertTrue(all(not a['weak_dimensions'] for a in actions))
                self.assertEqual(len(actions), len({a['family'] for a in actions}))

    def test_unbound_conflicting_and_untrusted_rows_do_not_prove_course(self):
        actions, _ = explore([score(2), score(3)], broken=('song:1:course:3',))
        self.assertEqual({a['course'] for a in actions}, {2})
        actions, _ = explore([score(2), score(3), score(3, high_score=700000)])
        self.assertEqual({a['course'] for a in actions}, {2})
        self.assertFalse(explore([score(3, stage_cnt=0)])[0])
        for meta in (dict(source='wahlap', source_account='q'),
                     dict(source='wahlap', merge_topology=['p', 'q'])):
            with self.assertRaises(ValueError):
                explore([score(3)], meta=meta)

    def test_no_lower_or_unproven_higher_refill_and_no_duplicate_weight(self):
        rows = [score(3, i) for i in range(1, 9)]
        self.assertFalse(explore(rows)[0])
        self.assertEqual(explore([score(3)])[0], explore([score(3)] * 1000)[0])

    def test_same_course_star_density_and_structure_remain_required(self):
        from dataclasses import replace
        from taiko_bot.portfolio.foundation_course import admits
        actions, index = explore([score(3)])
        a = actions[0]
        chart = ChartContext(a['chart_id'], a['family'], a['title'], 3, 2, None, {}, {})
        ref = dict(course=3, stars=2, peak=2)
        self.assertTrue(admits(chart, dict(peak4sHz=2), ref))
        self.assertFalse(admits(replace(chart, stars=3), dict(peak4sHz=2), ref))
        self.assertFalse(admits(chart, dict(peak4sHz=2.1), ref))
        self.assertFalse(admits(replace(chart, course=4), dict(peak4sHz=1), ref))
