"""Only isolated repeats are ineligible for a breakthrough headline."""
from unittest import TestCase
from unittest.mock import patch

import test_r2c_practice
from taiko_bot.makina import chapter_evidence, correspondence, ledger
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class HighlightSources(TestCase):
    def test_ambiguous_source_or_sibling_keeps_the_complete_page(self):
        def row(number, kind='play', pub='a', chart='x'):
            return dict(id=number, kind=kind, chart=chart, publication=pub)

        rows = [row(-1), row(0, pub='b'), row(1, 'goal', 'c'), row(2, pub='d'),
                row(3, 'growth-pb', 'd'), row(4, pub='e'), row(5, pub='e', chart='y')]
        stages = {-1: 1, 0: 5, 1: 5, 2: 6, 3: 7, 4: 8, 5: 5}
        select = chapter_evidence._highlight_sources
        # First play, goal at an equivalent stage and a publication with
        # multiple observations all survive. Another chart cannot join.
        self.assertEqual(select(rows, stages), rows[:5])
        self.assertEqual(select(rows, None), rows)
        for missing in (None, False, '5'):
            self.assertEqual(select(rows, {**stages, 1: missing}), rows)
        del stages[3]
        self.assertEqual(select(rows, stages), rows)

    def journey(self, source, offer=False):
        case = test_r2c_practice.Practice()
        self.addCleanup(case.doCleanups)
        w = case.setup_world(source=source, offer=offer)
        case.ask('makina')
        for turn in range(6):
            case.sync(*range(1, 17))
            if turn == 3:
                case.sync(2, high_score=956000, best_score_rank=7, full_combo_cnt=1, crown='gold')
            if offer and turn == 4:
                case.sync(20, high_score=811000, best_score_rank=4, clear_cnt=1, crown='silver')
            case.ask()
        w.now = ANCHOR + WEEK + 10
        return case

    def compare(self, case):
        w = case.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
            rows, unsure = correspondence._collect(tx, grant.player_id, ANCHOR, ANCHOR + WEEK)
            self.assertGreater(len(rows), 96)
            args = tx, grant, 'week', rows, unsure, ANCHOR, ANCHOR + WEEK, w.now, grant.display_charts
            with patch.object(chapter_evidence, 'verify', wraps=chapter_evidence.verify) as checks:
                actual = correspondence._body(*args)
                checked = checks.call_count
                checks.reset_mock()
                with patch.object(chapter_evidence, '_highlight_sources', side_effect=lambda items, _: items):
                    reference = correspondence._body(*args)
                self.assertLess(checked, checks.call_count)
            self.assertEqual(ledger.encode(actual), ledger.encode(reference))
            self.assertEqual(actual[0]['ids'], [row['id'] for row in rows])
            self.assertTrue(any(m['pb'] or m['crown'] for m in actual[1]))
            with patch.object(chapter_evidence, '_highlight_sources', side_effect=AssertionError('lost a card key')):
                # A month can quote a saved memory. Retain ordinary keys as well.
                start, end = correspondence._span('month', ANCHOR)
                self.assertTrue(correspondence.keepsakes.representative(tx, grant.player_id, start, end))
                monthly = correspondence._body(tx, grant, 'month', rows, unsure, start, end,
                                               end + 10, grant.display_charts)
                self.assertEqual(monthly[0]['ids'], actual[0]['ids'])
            return actual

    def test_mixed_goals_debut_and_extra_practice_across_pages(self):
        case = self.journey('wahlap', offer=True)
        _, moments = self.compare(case)
        self.assertTrue(any(m['first'] for m in moments))
        self.assertTrue(any(m['goal'] for m in moments))

    def test_counter_intervals_without_a_source_play_time(self):
        case = self.journey('hiroba')
        week, moments = self.compare(case)
        self.assertEqual(week['counts']['charts'], 16)
        self.assertTrue(all(m['at'] is None for m in moments))
