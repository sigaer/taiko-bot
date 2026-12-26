"""Archived reviews after a missing parent becomes readable. No live transport or player."""
import json
import unittest
from unittest.mock import patch

import test_r2c_equivalence as history
from test_native import action
from taiko_bot.makina import chapters
from taiko_bot.makina.release_calendar import ANCHOR


def corrected(cases, *, metadata):
    c = cases.opened('wahlap', action(1))
    first = dict(high_score=880000)
    if metadata:
        first.update(full_combo_cnt=1, crown='gold')
    c.w.rows[0].update(first if metadata else dict(high_score=875000))
    c.sync()  # no new play on this page
    c.sync(1, **first)
    c.sync()
    return c


def same_clock(cases):
    c = corrected(cases, metadata=False)
    w = c.w
    with cases.interrupt(w):
        c.ask()
        w.now = ANCHOR + 366 * 86400
        for name in ('季度 1', '周年'):
            cases.assertIn('820,000 → 880,000', c.ask('makina ' + name))
        paid = cases.credited(c)
    query = "SELECT kind,start_at,created_at,revision,payload FROM makina_review ORDER BY kind,start_at"
    original = c.sql(query)
    c.sync()
    with patch.object(chapters, 'summarize', wraps=chapters.summarize) as reads:
        c.ask()
        updated = c.sql(query)
        cases.assertEqual([row[:3] for row in original], [row[:3] for row in updated])
        changed = [row for old, row in zip(original, updated) if old != row]
        cases.assertEqual([(k, rev) for k, _, _, rev, _ in changed], [('season', 2), ('year', 2)])
        for _, _, _, _, raw in changed:
            entry, = json.loads(raw)['breakthroughs']
            cases.assertEqual((entry['before'], entry['after']), (875000, 880000))
        for name in ('季度 1', '周年', '分享 季度 1', '分享 周年'):
            page = c.ask('makina ' + name)
            cases.assertNotIn('820,000', page)
            if not name.startswith('分享'):
                cases.assertIn('875,000 → 880,000', page)
        cases.assertEqual(c.sql(query), updated)
        cases.assertEqual(reads.call_count, 2)
    cases.repeat(c, paid)


class ChapterReview(unittest.TestCase):
    def setUp(self):
        self.cases = history.EqualEvidence()
        self.addCleanup(self.cases.doCleanups)

    def test_a_real_pb_with_the_same_play_clock_and_a_new_baseline(self):
        same_clock(self.cases)
