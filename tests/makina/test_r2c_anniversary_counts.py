"""A single pass over the ledger must match the ordered dates, including an empty period."""
from datetime import datetime
import json
import unittest

import test_r2c_equivalence as fixtures
from taiko_bot.makina import keepsake_days, memories, practice_revision
from taiko_bot.makina.reward_weeks import SHANGHAI


DAY = 86400


def reference(events, at):
    charts, days = set(), set()
    for chart, exact, low, high in events:
        until = high if exact is None else exact
        if until is None or until >= at + DAY:
            continue
        charts.add(chart)
        final = datetime.fromtimestamp(until, SHANGHAI).date()
        if exact is not None or low is not None and datetime.fromtimestamp(low, SHANGHAI).date() == final:
            days.add(final)
    return dict(charts=len(charts) or None, practice_days=len(days) or None)


def delayed_album(case, source):
    c = case.opened(source, rows=4)
    w = c.w
    start = memories.midnight(datetime.fromtimestamp(w.now, SHANGHAI).date())
    # The PG fixture's initial collection is a minute before midnight.
    # Publish a same-day starting point before the first two plays.
    c.sync()
    c.ask()
    c.sync(1, 2)
    c.sync(1, 3, seconds=start + DAY + 15 - w.now)
    c.sync(4, seconds=DAY)
    c.ask()
    expected = {'charts': 2, 'practice_days': 1}
    events = c.sql("SELECT chart,occurred_at,interval_start,interval_end FROM practice_event e "
                   "WHERE kind='play' AND " + practice_revision.current())
    case.assertEqual(len(events), 5)
    case.assertEqual(reference(events, start), expected)
    case.assertEqual(reference(events, start + 2 * DAY),
                     dict(charts=4, practice_days=3 if source == 'wahlap' else 1))
    dates = [start + DAY * n for n in (2, -2, 0, 1, 2, 31, 100, 365, 731, 1096, 1461, 1826)]
    with w.engine.ledger.snapshot() as conn:
        args = conn, w.fx.player
        case.assertEqual(keepsake_days.totals(*args, []), {})
        case.assertEqual(keepsake_days.totals(*args, [start]), {start: expected})
        case.assertEqual(keepsake_days.totals(*args, iter(dates)), {d: reference(events, d) for d in dates})
    c.sync(seconds=1827 * DAY)
    c.ask()
    sql = "SELECT occurred_at,detail FROM personal_memory WHERE kind='day' ORDER BY occurred_at"
    cards = c.sql(sql)
    case.assertEqual(len(cards), 7)
    for at, raw in cards:
        detail = json.loads(raw)
        case.assertEqual({k: detail.get(k) for k in ('charts', 'practice_days')}, reference(events, at))
    c.ask()
    case.assertEqual(c.sql(sql), cards)


class AnniversaryCounts(unittest.TestCase):
    def test_precise_times_and_whole_intervals_exclude_the_next_midnight(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                case = fixtures.EqualEvidence()
                self.addCleanup(case.doCleanups)
                delayed_album(case, source)
