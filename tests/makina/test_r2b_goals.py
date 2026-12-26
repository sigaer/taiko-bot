"""The next goal follows its own line: realistic first, varied, bounded and honest when nothing fits."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room, iso
from r2_performance import cost, fill_history
from test_native import action
from taiko_bot.makina import goal_shortlist, goal_suggestions
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.goal_shortlist import CLOSE, FAR, LONG, OPEN, PER_LEVEL, READY, STRETCH
from taiko_bot.makina.reward_weeks import WEEK, week_start


def score(song, target=900000, *, ready=None, kind='stable_pb', challenge=None):
    b4 = dict(actionability=dict(readiness=ready)) if ready else None
    return dict(action(song), kind=kind, target=target, challenge=challenge, goal=f'达到 {target:,} 分',
                lifecycle=dict(field='high_score', threshold=target), evidence=dict(b4=b4, details={}))


def crown(song, kind='full_combo', *, ready=None):
    b4 = dict(actionability=dict(readiness=ready)) if ready else None
    return dict(action(song), module='crown', kind=kind, goal='取得皇冠', target=None,
                lifecycle=dict(field=kind + '_cnt', threshold=1), evidence=dict(b4=b4, details={}))


def specialist(song, stage='进阶'):
    return dict(action(song), module='specialist', kind='train_complex', goal=f'练习复合 · {stage}', target=None,
                lifecycle={}, evidence=dict(details=dict(fit=dict(stage=stage))))


def bonus(*gold, levels=('daily', 'growth', 'stretch')):
    reached = {'three_levels'} if len(levels) == 3 else set()
    return dict(extras=set(), progress=dict(levels=set(levels), gold=set(gold), played=True, prior=False,
                                            reached=reached))


GOLD = bonus('song:98:course:4', 'song:99:course:4')
IDLE = bonus()


class Conn:
    """Settlement hands over no fresh capture here: the stored observations must be enough."""
    def __init__(self, observations):
        self.observations = observations

    def execute(self, query, args):
        if query.startswith('SELECT'):
            return [(chart, json.dumps(item)) for chart, item in self.observations.items()]
        self.ids = json.loads(args[1])


def observation(value, stage=1):
    return dict(state='present', source='wahlap', record=dict(
        high_score=value, best_score_rank=4, stage_cnt=8, clear_cnt=int(stage > 0),
        full_combo_cnt=int(stage > 1), dondaful_combo_cnt=int(stage > 2)))


def spec(card, category=None):
    card = dict(card, readiness=((card['evidence'].get('b4') or {}).get('actionability') or {}).get('readiness'),
                trainingStage=(card['evidence'].get('details', {}).get('fit') or {}).get('stage'))
    category = category or dict(pb='score_growth', specialist='specialist', crown='crown')[card['module']]
    return dict(category=category, chart=card['chart_id'], action=card, predicate=card)


class ReachTests(unittest.TestCase):
    def reach(self, card, value, *, gold=False, fresh=True, stage=1):
        return goal_shortlist.reach(spec(card), observation(value, stage), gold=gold, fresh=fresh)

    def test_each_line_is_judged_by_itself(self):
        card = score(1, ready='reasonable_stretch')
        self.assertEqual(self.reach(card, 898800), CLOSE)
        self.assertEqual(self.reach(card, 898800, gold=True), FAR)
        self.assertEqual(self.reach(card, 938000, gold=True), CLOSE)
        self.assertEqual(self.reach(card, 900000, gold=True), OPEN)

    def test_the_owner_example_is_never_near_without_a_prediction(self):
        self.assertEqual(self.reach(score(1), 820000), FAR)
        self.assertEqual(self.reach(score(1, ready='ready_now'), 820000), LONG)
        self.assertEqual(self.reach(score(1, ready='ready_now'), 820000, gold=True), FAR)
        self.assertEqual(self.reach(score(1, ready='ready_now'), 820000, fresh=False), FAR)

    def test_existing_prediction_is_reused_and_expires(self):
        card = score(1, 880000, ready='ready_now', challenge=930000)
        self.assertEqual(self.reach(card, 860000), READY)
        self.assertEqual(self.reach(card, 860000, fresh=False), OPEN)
        # Gold here is 928,000, inside the separately verified challenge score.
        self.assertEqual(self.reach(card, 890000, gold=True), STRETCH)
        self.assertEqual(self.reach(score(1, 880000, ready='ready_now'), 890000, gold=True), OPEN)

    def test_the_same_points_mean_different_things_to_a_beginner_and_an_expert(self):
        self.assertEqual(self.reach(score(1, 540000), 500000), OPEN)
        self.assertEqual(self.reach(score(1, 994000), 990000), OPEN)
        self.assertEqual(self.reach(score(1, 999000), 990000), FAR)
        self.assertEqual(self.reach(score(1, 994000, ready='ready_now'), 990000), CLOSE)
        self.assertEqual(self.reach(score(1, 1000000), 999000), FAR)

    def test_crowns_use_their_step_and_attempt_evidence_not_points(self):
        self.assertEqual(self.reach(crown(1, ready='ready_now'), 820000), READY)
        self.assertEqual(self.reach(crown(1), 820000), OPEN)
        self.assertEqual(self.reach(crown(1, 'dondaful_combo'), 990000), FAR)
        self.assertEqual(self.reach(crown(1, 'dondaful_combo'), 990000, stage=2), OPEN)
        self.assertEqual(self.reach(specialist(1), 820000), OPEN)


class ShortlistTests(unittest.TestCase):
    def refresh(self, cards):
        by_chart, latest, kinds = {}, {}, {}
        for number, (card, value) in enumerate(cards, 1):
            chart, content = card['chart_id'], spec(card)
            by_chart.setdefault(chart, []).append(dict(id=number, status='offered', spec=content))
            latest[chart] = observation(value)
            kinds[number] = (goal_shortlist.lane(content, latest[chart]), card['chart_id'])
        conn = Conn(latest)
        with patch.object(goal_shortlist.evidence, '_complete_counters', return_value=True):
            goal_shortlist.refresh(conn, 'synthetic', by_chart, {})
        return conn.ids, kinds

    def test_distant_scores_cannot_crowd_out_other_practice(self):
        far = [(score(i, kind='challenge_pb'), 700000) for i in range(1, 30)]
        others = [(crown(40), 820000), (crown(41, 'dondaful_combo'), 820000), (specialist(42, '挑战'), 820000)]
        ids, kinds = self.refresh(others + far)
        self.assertEqual(len(ids), PER_LEVEL)
        self.assertEqual([kinds[i][0] for i in ids[:2]], ['specialist', 'full_combo'])
        self.assertIn('score', {kinds[i][0] for i in ids})

    def test_near_gold_survives_many_nearer_ordinary_goals(self):
        # Ordinary lines 100 points away, all with gold out of reach, against one gold 2,000 away.
        cards = [(score(50, 890000), 932000)]
        cards += [(score(i), 899900) for i in range(1, 30)]
        by_chart = {}
        latest = {}
        for number, (card, value) in enumerate(cards, 1):
            by_chart[card['chart_id']] = [dict(id=number, status='completed' if number == 1 else 'offered',
                                               spec=spec(card))]
            latest[card['chart_id']] = observation(value)
        conn = Conn(latest)
        with patch.object(goal_shortlist.evidence, '_complete_counters', return_value=True):
            goal_shortlist.refresh(conn, 'synthetic', by_chart, {})
        self.assertEqual(len(conn.ids), PER_LEVEL)
        self.assertIn(1, conn.ids)

    def test_size_is_bounded_for_any_history(self):
        cards = [(make(i), 820000) for i in range(1, 400)
                 for make in (score, crown, specialist, lambda n: score(n, kind='light_pb'))]
        ids, _ = self.refresh(cards)
        self.assertLessEqual(len(ids), 3 * PER_LEVEL)
        self.assertEqual(len(ids), len(set(ids)))


class SelectionTests(unittest.IsolatedAsyncioTestCase):
    def room(self, cards, scores):
        """Deliver exactly these cards through the native sheet, at these synthetic scores."""
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        w = Room(temp.name, delivered=False)
        for song, value in scores.items():
            w.row(song)['high_score'] = value
        w.now += 60
        w.publish(w.now - 5)
        # Production predictions carry a deadline. Old cards without one are covered by test_r2c_goals.
        for card in cards:
            if card['evidence'].get('b4'):
                card['evidence']['details'].setdefault('b4ValidUntil', iso(w.now + WEEK))
        w.fx.offer(cards)
        w.deliver()
        return w

    def read(self, w, function=goal_suggestions.select, extras=IDLE, **options):
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return function(conn, grant, w.now, extras, catalog=load_catalog(grant._songs), **options)

    @staticmethod
    def songs(items):
        return [int(item.chart.split(':')[1]) for item in items]

    async def test_third_gold_prefers_the_gold_that_is_really_near(self):
        w = self.room([score(3), score(5, 896000)], {3: 898800, 5: 895000})
        await w.reply('makina')
        w.practice(5, high_score=935600)
        await w.reply('makina 结算')
        found = self.read(w, extras=GOLD)
        self.assertEqual(self.songs(found), [5, 3])
        self.assertEqual(found[0].gold_gap, 2000)
        self.assertEqual((found[1].ordinary_gap, found[1].gold_gap), (1200, 41200))
        self.assertEqual(self.songs(self.read(w, extras=GOLD, single=True)), [5])
        # With both extras open, the two-in-one goal still doesn't win on its reward.
        both = bonus('song:98:course:4', 'song:99:course:4', levels=('daily', 'stretch'))
        self.assertEqual(self.songs(self.read(w, extras=both, single=True)), [5])

    async def test_a_distant_goal_is_listed_but_never_the_default(self):
        w = self.room([score(3)], {3: 820000})
        reply = await w.reply('makina')
        self.assertFalse(reply.screen.companion.options)
        front = self.read(w, extras=GOLD, single=True)
        self.assertEqual((tuple(front), front.reason), ((), 'far'))
        listed = self.read(w)
        self.assertEqual((self.songs(listed), listed.reason), ([3], 'far'))
        w = self.room([score(3), specialist(4)], {3: 820000})
        await w.reply('makina')
        self.assertEqual(self.songs(self.read(w, extras=GOLD, single=True)), [4])

    async def test_no_goal_has_its_own_reason(self):
        w = self.room([score(3)], {3: 895000})
        await w.reply('makina')
        w.fx.set_offered(3, False)
        for single in (True, False):
            found = self.read(w, single=single)
            self.assertEqual((tuple(found), found.reason), ((), 'none'))

    async def test_levels_and_preferences(self):
        cases = [
            ('beginner', [score(1, 540000, ready='ready_now'), score(2), crown(3, 'dondaful_combo')], {1: 500000}, 1),
            ('middle', [score(1, 880000, ready='ready_now'), score(2, 990000), crown(3)], {1: 850000}, 1),
            ('expert', [score(1, 996000, ready='ready_now'), score(2, 1000000)], {1: 993000, 2: 998000}, 1),
            ('score pusher', [score(1), score(2), specialist(3)], {1: 899000, 2: 897000}, 1),
            ('specialist', [specialist(3), score(1), score(2)], {}, 3),
            ('crown hunter', [crown(3, ready='ready_now'), score(1), specialist(4)], {1: 880000}, 3),
        ]
        for name, cards, scores, expected in cases:
            with self.subTest(player=name):
                w = self.room(cards, scores)
                await w.reply('makina')
                self.assertEqual(self.songs(self.read(w, single=True)), [expected])

    async def test_practised_direction_breaks_a_tie_that_points_cannot(self):
        w = self.room([score(1), specialist(3), specialist(4)], {1: 870000})
        await w.reply('makina')
        self.assertEqual(self.songs(self.read(w, single=True)), [1])
        w.practice(3)
        await w.reply('makina 结算')
        self.assertEqual(self.read(w, single=True)[0].lane, 'specialist')

    async def test_list_spreads_kinds_and_no_badge_has_points(self):
        w = self.room([*(score(i) for i in range(1, 7)), crown(7), specialist(8), specialist(19)],
                      {i: 870000 for i in range(1, 7)})
        await w.reply('makina')
        found = self.read(w)
        self.assertEqual({item.lane for item in found[:4]}, {'score', 'full_combo', 'specialist', 'new'})
        for item in found:
            if item.lane != 'score':
                self.assertIsNone(item.aim)
                self.assertFalse(item.near)

    async def test_a_stuck_or_untouched_goal_gives_up_the_front(self):
        w = self.room([score(1), specialist(3)], {1: 899000})
        await w.reply('makina')
        self.assertEqual(self.songs(self.read(w, single=True)), [1])
        for _ in range(goal_suggestions.REST_TRIES):
            w.practice(1)
        await w.reply('makina 结算')
        self.assertEqual(self.songs(self.read(w, single=True)), [3])
        self.assertIn(1, self.songs(self.read(w)))
        w.practice(1, high_score=899500)
        await w.reply('makina 结算')
        self.assertEqual(self.songs(self.read(w, single=True)), [1])

        w = self.room([crown(1), crown(3), crown(5)], {})
        await w.reply('makina')
        shown = set()
        for _ in range(5):
            w.now += WEEK
            shown.update(self.songs(self.read(w, single=True)))
        self.assertEqual(shown, {1, 3, 5})

    async def test_session_has_three_different_purposes(self):
        w = self.room([specialist(1, '巩固'), score(2), crown(3), specialist(4)],
                      {2: 880000})
        await w.reply('makina')
        found = self.read(w, goal_suggestions.session)
        self.assertEqual(self.songs((found.warmup, found.challenge)), [1, 3])
        self.assertIsNone(found.carry)
        w.practice(2, high_score=885000)
        await w.reply('makina 结算')
        found = self.read(w, goal_suggestions.session)
        self.assertEqual(self.songs((found.warmup, found.carry, found.challenge)), [1, 2, 3])
        found = self.read(w, goal_suggestions.session, exclude={'song:1:course:4', 'song:3:course:4'})
        self.assertIsNone(found.challenge)
        self.assertEqual(self.songs((found.warmup, found.carry)), [4, 2])
        self.assertEqual(self.read(w, goal_suggestions.session, exclude={f'song:{i}:course:4' for i in range(9)}),
                         goal_suggestions.Session())

    async def test_reads_do_not_grow_with_history(self):
        w = self.room([score(1), score(2), specialist(3), crown(4)], {1: 898000})
        await w.reply('makina')

        def measure():
            with cost() as totals:
                self.read(w)
                self.read(w, goal_suggestions.session)
            return totals
        before = measure()
        fill_history(w.path, week_start(w.now) - 8 * WEEK, 8192)
        after = measure()
        self.assertEqual(after['sql'], before['sql'])
        self.assertLess(after['steps'], before['steps'] * 2)
        with sqlite3.connect(w.path) as conn:
            hint, = conn.execute('SELECT choices FROM makina_goal_hint').fetchone()
        self.assertLessEqual(len(json.loads(hint)), 3 * PER_LEVEL)


if __name__ == '__main__':
    unittest.main()
