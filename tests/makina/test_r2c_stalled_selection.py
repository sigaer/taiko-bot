"""Stalled goals remain selectable without displacing a helpful next song."""
import json
from random import Random
import unittest

from experience import iso
from test_native import action
from test_r2b_goals import score
import test_r2c_practice as practice
from taiko_bot.makina import checklist, goal_shortlist, goal_suggestions
from taiko_bot.makina.display_catalog import load_catalog


def issue_nine(c, card=action):
    w = c.w
    for offset in range(1, 10, 3):
        c.sync()
        w.fx.offer([card(i) for i in range(offset, offset + 3)])
        w.deliver()
        c.ask()
    ids = {json.loads(raw)['chart']: i for i, raw in c.sql('SELECT id,spec FROM practice_target')
           if json.loads(raw)['category'] == 'score_growth'}
    c.assertEqual(len(ids), 9)
    return ids


def stalled_after_pb(c):
    """Nine real issued targets. The first eight improved once and then stalled."""
    w, ids = c.w, issue_nine(c)
    c.sync(*range(1, 9), high_score=899590)
    c.ask()
    for _ in range(5):
        c.sync(*range(1, 9))
        c.ask()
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
    def test_an_unverifiable_score_cannot_displace_a_valid_goal(self):
        for changes in ((dict(stage_cnt=2), dict(stage_cnt=9)),
                        (dict(high_score=899500),),
                        (dict(best_score_rank=2),),
                        (dict(high_score=899790, stage_cnt=8),),
                        (dict(high_score=899790, highscore_datetime='2025-01-01T10:41:52+08:00'),),
                        (dict(high_score=899790, highscore_datetime='not-date'),)):
            with self.subTest(changes=changes):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=9)
                for row in w.rows:
                    row['high_score'] = 899590 if row['song_no'] < 9 else 899000
                ids = issue_nine(c)
                ninth = ids['song:9:course:4']
                for update in changes:
                    c.sync(*range(1, 9), **update)
                    c.ask()
                    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
                        catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
                        valid = goal_suggestions.by_id(conn, grant, w.now, list(ids.values()), catalog)
                        self.assertEqual(set(valid), {ninth})
                        home = goal_suggestions.select(conn, grant, w.now, None, single=True, catalog=catalog)
                        self.assertEqual([item.number for item in home], [ninth])

    def test_predictions_expire_before_the_next_score_sync(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=9)
        for row in w.rows:
            row['high_score'] = 990000 if row['song_no'] < 9 else 895000
        deadline = w.now + 1800

        def card(song):
            if song == 9:
                return score(song)
            result = score(song, target=994500, ready='ready_now')
            result['evidence']['details']['b4ValidUntil'] = iso(deadline)
            return result

        ids = issue_nine(c, card)
        ninth = ids['song:9:course:4']
        for instant in (deadline, deadline + 1):
            w.now = instant
            c.ask('makina')
            with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
                catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
                explicit = goal_suggestions.by_id(conn, grant, w.now, list(ids.values()), catalog)
                self.assertEqual(len(explicit), 9)
                self.assertEqual(len(goal_shortlist.read(conn, grant.player_id)), goal_shortlist.PER_LEVEL)
                front = goal_suggestions.select(conn, grant, w.now, None, single=True, catalog=catalog)
                self.assertEqual(len(front), 1)
                if instant == deadline:
                    self.assertEqual(front[0].aim, 4500)
                    self.assertTrue(all(item.daily for item in explicit.values()))
                else:
                    self.assertEqual(front[0].number, ninth)
                    self.assertTrue(all(item.distant for n, item in explicit.items() if n != ninth))

    def test_eight_stalled_after_an_early_pb_cannot_hide_the_ninth_live_goal(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=9)
        for row in w.rows:
            row['high_score'] = 899000
        stalled_after_pb(c)

    def test_same_song_different_goal_starts_and_five_plays_in_one_interval(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=1)
        w.rows[0]['high_score'] = 899000
        c.sync()
        w.fx.offer([score(1)])
        w.deliver()
        c.ask()
        c.sync(1, high_score=899590)
        c.ask()
        c.sync(1, stage_cnt=14)  # Five more plays after the first PB, with no change to the score.
        c.ask()
        c.sync()
        w.fx.offer([dict(score(1, 904000), actionId='later')])
        w.deliver()
        c.ask()
        ids = {json.loads(raw)['action']['target']: n for n, raw in c.sql('SELECT id,spec FROM practice_target')
               if json.loads(raw)['category'] == 'score_growth'}
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
            both = goal_suggestions.by_id(conn, grant, w.now, list(ids.values()), catalog)
            old, new = both[ids[900000]], both[ids[904000]]
            self.assertEqual((old.stalled, old.tries, new.daily, new.tries), (True, 6, True, 0))
            front = goal_suggestions.select(conn, grant, w.now, None, single=True, catalog=catalog)
            self.assertEqual([item.number for item in front], [new.number])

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
