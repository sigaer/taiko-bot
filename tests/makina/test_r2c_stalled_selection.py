"""Stalled goals remain selectable without displacing a helpful next song."""
import json
from random import Random
import unittest

from test_native import action
import test_r2c_practice as practice
from taiko_bot.makina import checklist, goal_shortlist, goal_suggestions
from taiko_bot.makina.display_catalog import load_catalog


def stalled_after_pb(c):
    """Nine real issued targets. The first eight improved once and then stalled."""
    w = c.w
    for offset in range(1, 10, 3):
        c.sync()
        w.fx.offer([action(i) for i in range(offset, offset + 3)])
        w.deliver()
        c.ask()
    c.sync(*range(1, 9), high_score=899590)
    c.ask()
    for _ in range(5):
        c.sync(*range(1, 9))
        c.ask()
    ids = {json.loads(raw)['chart']: i for i, raw in c.sql('SELECT id,spec FROM practice_target')
           if json.loads(raw)['category'] == 'score_growth'}
    c.assertEqual(len(ids), 9)
    ninth = ids['song:9:course:4']
    with w.fx.reader.grant(w.fx.actor) as g, w.engine.ledger.snapshot() as db:
        catalog = load_catalog(g._songs, g.catalog_revision, g.source)
        all_nine = goal_suggestions.by_id(db, g, w.now, list(ids.values()), catalog)
        c.assertEqual(set(all_nine), set(ids.values()))
        c.assertTrue(all(t.stalled for n, t in all_nine.items() if n != ninth))
        c.assertEqual((all_nine[ninth].daily, all_nine[ninth].aim), (True, 1000))
        c.assertLessEqual(len(goal_shortlist.read(db, g.player_id)), 24)
        home = goal_suggestions.select(db, g, w.now, None, single=True, catalog=catalog)
        c.assertEqual([item.number for item in home], [ninth])
        c.assertEqual(goal_suggestions.session(db, g, w.now, None, catalog=catalog).warmup.number, ninth)
    for page in ('适用目标', '清单'):
        c.assertIn('合成曲 9', c.ask('makina ' + page))
    first = ids['song:1:course:4']
    paid = c.sql('SELECT * FROM reward ORDER BY id')
    c.assertIn('加好了', c.ask(f'makina 加入清单 目标 {first}'))
    with w.engine.ledger.snapshot() as db:
        entry, = checklist.entries(db, w.fx.player)
        c.assertEqual(entry['target_id'], first)
    c.assertEqual(c.sql('SELECT * FROM reward ORDER BY id'), paid)
    c.sync(1, high_score=899800)
    c.ask()
    with w.fx.reader.grant(w.fx.actor) as g, w.engine.ledger.snapshot() as db:
        c.assertTrue(goal_suggestions.by_id(db, g, w.now, [first], catalog)[first].daily)
        home = goal_suggestions.select(db, g, w.now, None, single=True, catalog=catalog)
        c.assertEqual([item.number for item in home], [first])


class StalledSelection(unittest.TestCase):
    def test_eight_stalled_after_an_early_pb_cannot_hide_the_ninth_live_goal(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=9)
        for row in w.rows:
            row['high_score'] = 899000
        stalled_after_pb(c)

    def test_staggered_starts_match_an_exhaustive_rerank(self):
        rng = Random(42027)
        for count in (1, 7, 8, 9, 16, 24, 71, 1000):
            for _ in range(15):
                queue, exhaustive, stalls = {}, {}, set()
                for chart in range(count):
                    if rng.randrange(3):
                        stalls.add(chart)
                    for probe in rng.choice(((True,), (False,), (True, False))):
                        distance = rng.randrange(goal_shortlist.SPENT)
                        hold = distance >= goal_shortlist.LONG or (not probe and rng.randrange(4) == 0)
                        rank = (hold, distance, rng.randrange(40001), -(chart * 2 + int(probe) + 1))
                        queue[chart, probe] = rank
                        if probe and chart in stalls:
                            rank = (True, *rank[1:])
                        exhaustive[chart] = min(rank, exhaustive.get(chart, rank))

                def check(charts):
                    self.assertLessEqual(len(charts), goal_shortlist.PER_LEVEL)
                    return charts & stalls

                self.assertEqual(goal_shortlist._front(queue, True, check),
                                 sorted(exhaustive.values())[:goal_shortlist.PER_LEVEL])

    def test_probe_only_the_contenders_when_there_is_competition(self):
        limit = goal_shortlist.PER_LEVEL
        queue = {(i, True): (False, goal_shortlist.CLOSE, i, -i) for i in range(1, 1001)}
        probes = []

        def check(charts):
            probes.append(charts)
            return set()

        goal_shortlist._front(dict(list(queue.items())[:limit]), False, check)
        self.assertEqual(probes, [])
        ids = [-row[-1] for row in goal_shortlist._front(queue, True, check)]
        self.assertEqual(ids, list(range(1, limit + 1)))
        self.assertEqual(probes, [set(ids)])
