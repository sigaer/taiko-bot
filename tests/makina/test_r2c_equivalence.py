"""Regressions where a delayed contradiction must change what can earn *future* benefits."""
from contextlib import nullcontext
import json
import unittest

from experience import iso
from test_r2b_goals import crown, score
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import goal_rewards, practice_revision
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


CHART = 'song:1:course:4'


class EqualEvidence(unittest.TestCase):
    setup = staticmethod(practice.Practice.setup_world)
    interrupt = staticmethod(interrupted_history)

    def opened(self, source, *cards, rows=3):
        case = practice.Practice()
        self.addCleanup(case.doCleanups)
        w = self.setup(case, rows=rows, source=source)
        case.ask()
        for index, card in enumerate(cards):
            w.fx.offer([dict(card, actionId=f'issued-{index}')])
            w.deliver()
            case.ask()
            case.sync()  # A fresh verified observation strictly after this delivery.
            case.ask()
        return case

    @staticmethod
    def credited(case):
        return case.sql("SELECT * FROM reward ORDER BY id")

    def repeat(self, case, previously):
        before = self.credited(case)
        self.assertTrue(set(previously).issubset(before))
        self.assertEqual(case.scalar("SELECT COUNT(*) FROM practice_evidence_gap"), 0)
        events = case.sql('SELECT * FROM practice_event ORDER BY id')
        case.sync()
        case.ask()
        case.ask()
        self.assertEqual(self.credited(case), before)
        self.assertEqual(case.sql('SELECT * FROM practice_event ORDER BY id'), events)
        self.assertEqual(case.sql('SELECT exp,sand,bond FROM profile'),
                         case.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward'))
        return audit.ProgressAudit.assert_history(case)

    @staticmethod
    def facts(case):
        with case.w.engine.ledger.snapshot() as conn:
            return sorted((row['chart'], row['kind'], row['week'], row['gold'])
                          for row in goal_rewards.facts(conn, case.w.fx.player))

    @staticmethod
    def trios(case):
        return case.sql("SELECT week,exp,sand FROM reward WHERE entitlement='continuous/weekly/three_golds'")

    def test_a_later_unchanged_publication_does_not_own_the_first_crown(self):
        for mode in ('split', 'repeat', 'metadata', 'standing'):
            for restore in (False, True):
                with self.subTest(mode=mode, restore=restore):
                    self.crown_edges(mode, restore)

    def crown_edges(self, mode, restore):
        c = self.opened('wahlap', crown(1) if mode == 'standing' else practice.action(1))
        w = c.w
        metadata = mode in ('metadata', 'standing')
        first = dict(high_score=880000, full_combo_cnt=1, crown='gold')
        if metadata:
            w.rows[0].update(first)
            c.sync()
        else:
            c.sync(1, **first)
        fc = w.now - 15
        if mode == 'split':
            c.sync(1, high_score=950000, full_combo_cnt=2, dondaful_combo_cnt=1, crown='dondaful')
        else:
            c.sync(1, **first)
        last = w.now - 15
        c.sync()  # the accessible endpoint has not itself changed
        with self.interrupt(w) if restore else nullcontext():
            c.ask()
            c.ask('makina 收藏回忆 1')
            favorite = c.scalar('SELECT favorite_at FROM personal_memory WHERE number=1')
            self.assertIsNotNone(favorite)
            paid = self.credited(c)
        c.sync()
        c.ask()
        self.assertEqual(c.scalar('SELECT favorite_at FROM personal_memory WHERE number=1'), favorite)
        expected = [] if metadata else [(fc, [2])]
        if mode == 'split':
            expected.append((last, [3]))
        active = c.sql("SELECT occurred_at,detail FROM practice_event e WHERE kind='growth-crown' AND "
                       + practice_revision.current() + ' ORDER BY occurred_at')
        self.assertEqual([(at, json.loads(raw)['crowns']) for at, raw in active], expected)
        stages = {2: 'full_combo', 3: 'dondaful_combo'}
        claims = sorted(stages[k] for _, group in expected for k in group)
        self.assertEqual(sorted(e.crown for e in c.experiences() if e.crown), claims)
        cards = [json.loads(raw) for raw, in c.sql('SELECT detail FROM personal_memory')]
        self.assertEqual(sorted(a['crown'] for a in cards if a.get('crown')), claims)
        if metadata:
            self.assertFalse(any(set(a.get('tags', ())) & {'combo', 'perfect', 'pb'} for a in cards))
            self.assertFalse(any('全连' in a.get('line', '') or '全良' in a.get('line', '') for a in cards))
            self.assertEqual(c.count("kind='growth-pb' AND " + practice_revision.current('practice_event')), 0)
            self.assertEqual(any(e.goal for e in c.experiences()), mode == 'standing')
        counts = self.repeat(c, paid)
        self.assertEqual((counts.get('fc', 0), counts.get('df', 0)), (int(not metadata), int(mode == 'split')))

    def test_an_earlier_pass_can_support_a_later_independent_gold_after_a_reset(self):
        for source in ('wahlap', 'hiroba'):
            for gained in (True, False):
                for restore in (False, True):
                    with self.subTest(source=source, gained=gained, restore=restore):
                        self.reset_then_improve(source, gained, restore)

    def reset_then_improve(self, source, gained, restore):
        c = self.opened(source, score(1), score(2), score(3))
        c.sync(1, stage_cnt=12, high_score=909000)
        c.sync(1, stage_cnt=9, high_score=915000, seconds=WEEK)
        with self.interrupt(c.w) if restore else nullcontext():
            c.ask()
            # The first return to twelve cannot establish an upgrade.
            c.sync(1, stage_cnt=12, high_score=920000 if gained else 955000, seconds=WEEK)
            c.ask()
            c.sync(1, stage_cnt=13, high_score=955000)
            last = c.w.fx.publication['commitId']
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        # Restoring an earlier pass must preserve an independently proved
        # upgrade. A repeated standing with no improvement remains ordinary.
        expected = [(CHART, 'goal', ANCHOR, False)]
        week = ANCHOR + 2 * WEEK
        if gained:
            expected.append((CHART, 'gold', week, True))
        self.assertCountEqual(self.facts(c), expected)
        self.assertEqual(c.sql("SELECT publication FROM practice_event e WHERE kind='gold' AND "
                               + practice_revision.current()), [(last,)] if gained else [])
        c.sync(2, 3, high_score=955000)
        c.ask()
        self.assertEqual(self.trios(c), [(week, 15, 15)] if gained else [])
        amount = 30 if gained else 26
        self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward'"), [(amount, amount)])
        self.assertEqual(self.repeat(c, paid)['gold_pass'], 3 if gained else 2)

    def test_a_score_correction_cannot_date_a_gold_with_the_next_stalled_play(self):
        for restore in (False, True):
            with self.subTest(restore=restore):
                c = self.opened('wahlap', score(1), score(2), score(3))
                c.w.rows[0]['high_score'] = 955000
                c.sync()  # No new play. The score is already there.
                c.sync(1, seconds=WEEK)
                with self.interrupt(c.w) if restore else nullcontext():
                    c.ask()
                    paid = self.credited(c)
                c.sync()
                c.ask()
                self.assertEqual(self.facts(c), [(CHART, 'goal', None, True)])
                self.assertEqual(c.sql("SELECT reward_week FROM practice_event e WHERE kind='play' AND "
                                       + practice_revision.current()), [(ANCHOR + WEEK,)])
                self.assertFalse(c.sql("SELECT id FROM practice_event e WHERE kind='growth-pb' AND "
                                       + practice_revision.current()))
                c.sync(2, 3, high_score=958000)
                c.ask()
                self.assertFalse(self.trios(c))
                self.assertEqual(self.repeat(c, paid)['gold_pass'], 3)

    def test_a_paid_gold_may_contain_the_pass_or_only_the_upgrade(self):
        for source in ('wahlap', 'hiroba'):
            for batch in (False, True):
                with self.subTest(source=source, batch=batch):
                    self.grant_case(source, batch)

    def grant_case(self, source, batch):
        c = self.opened(source, score(1))
        c.sync(1, stage_cnt=12, high_score=909000)
        c.sync(1, stage_cnt=8, high_score=889000)
        with self.interrupt(c.w):
            c.ask()
            c.sync(1, stage_cnt=9, high_score=915000, seconds=WEEK)
            if not batch:
                c.ask()
            c.sync(1, stage_cnt=10, high_score=955000)
            c.ask()
            paid = self.credited(c)
        # With no authoritative play clock, the first pass spanned
        # two weeks and the grade alone received four. The recovered
        # pass is still due. A paid ten already includes that six.
        amounts = [4] if source == 'hiroba' else ([10] if batch else [6, 4])
        query = "SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"
        expected = [(ANCHOR + WEEK, amount, amount) for amount in amounts]
        self.assertEqual(c.sql(query), expected)
        c.sync()
        c.ask()
        self.assertEqual(self.facts(c), [(CHART, 'goal', ANCHOR, False)])
        if source == 'hiroba':
            expected.append((ANCHOR, 6, 6))
        self.assertEqual(c.sql(query), expected)
        self.assertEqual(self.repeat(c, paid)['gold_pass'], 0)

    def test_a_complete_hiroba_pair_after_a_gap_retains_its_own_week(self):
        for restore in (False, True):
            for batch in (False, True):
                with self.subTest(restore=restore, batch=batch):
                    self.hiroba_pair(restore, batch)

    def hiroba_pair(self, restore, batch):
        c = self.opened('hiroba', score(1))
        c.sync()
        c.sync(seconds=WEEK)
        with self.interrupt(c.w) if restore else nullcontext():
            c.ask()
            # Both sides of the following interval have their own complete
            # counters and captures. Neither uses the inaccessible W1 page.
            c.sync(1, stage_cnt=9, high_score=915000)
            if not batch:
                c.ask()
            c.sync(1, stage_cnt=10, high_score=955000)
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        week = ANCHOR + WEEK
        self.assertCountEqual(self.facts(c), [(CHART, 'goal', week, False), (CHART, 'gold', week, True)])
        self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"),
                         [(week, amount, amount) for amount in ([10] if batch else [6, 4])])
        self.assertEqual(c.sql("SELECT week,slot FROM weekly_reward_opportunity"), [(week, 1)])
        self.assertEqual(self.repeat(c, paid)['gold_pass'], 1)

    def test_a_capped_payment_of_four_can_also_cover_an_ordinary_pass(self):
        c = self.opened('wahlap', rows=7)
        c.w.fx.offer([score(1), *(crown(i) for i in range(2, 6)), score(6), score(7)])
        c.w.deliver()
        c.ask()
        c.sync()
        c.ask()
        c.sync(1, stage_cnt=12, high_score=909000)
        c.sync(1, stage_cnt=8, high_score=889000, seconds=WEEK)
        with self.interrupt(c.w):
            c.ask()
            c.sync(2, 3, 4, 5, 6, high_score=955000, full_combo_cnt=1, best_score_rank=7, crown='gold')
            c.sync(7, high_score=915000)
            c.ask()
            query = "SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"
            self.assertEqual(c.sql(query), [(ANCHOR + WEEK, v, v) for v in (20, 20, 20, 20, 10, 6)])
            c.sync(1, stage_cnt=9, high_score=915000)
            c.sync(1, stage_cnt=10, high_score=955000)
            c.ask()
            paid = self.credited(c)
            grants = c.sql(query)
            self.assertEqual(grants[-1], (ANCHOR + WEEK, 4, 4))
        c.sync()
        c.ask()
        self.assertEqual([r for r in self.facts(c) if r[0] == CHART], [(CHART, 'goal', ANCHOR, False)])
        self.assertEqual(c.sql(query), grants)
        self.repeat(c, paid)

    def test_a_score_reset_also_requires_a_fresh_baseline_for_the_other_goal(self):
        for restore in (False, True):
            with self.subTest(restore=restore):
                self.score_case(restore)

    def score_case(self, restore):
        c = self.opened('wahlap', score(1), crown(1))
        c.sync(1, stage_cnt=9, high_score=955000)
        first = c.w.fx.publication['commitId']
        c.sync(1, stage_cnt=10, high_score=889000, seconds=WEEK)
        with self.interrupt(c.w) if restore else nullcontext():
            c.ask()
            c.sync(1, stage_cnt=11, high_score=960000, seconds=WEEK, full_combo_cnt=1)
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        # The first return above the old best is a new baseline.
        # The previous edge also cannot establish a new FC.
        self.assertEqual(self.facts(c), [(CHART, 'goal', ANCHOR, True)])
        self.assertEqual(c.sql("SELECT publication FROM practice_event e WHERE kind='play' AND "
                               + practice_revision.current()), [(first,)])
        expected = ([(ANCHOR + 2 * WEEK, 12, 12)] if restore else []) + [(ANCHOR, 10, 10)]
        self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"),
                         expected)
        self.repeat(c, paid)

    def test_a_verified_new_perfect_after_a_score_drop_has_its_own_clock(self):
        for restore in (False, True):
            for exact in (False, True):
                with self.subTest(restore=restore, exact=exact):
                    self.perfect_case(restore, exact)

    def perfect_case(self, restore, exact):
        c = self.opened('wahlap', score(1), crown(1))
        w = c.w
        c.sync(1, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        c.sync(1, seconds=WEEK, high_score=910000, best_score_rank=5,
               highscore_datetime=iso(w.now + WEEK - 15))
        with self.interrupt(w) if restore else nullcontext():
            c.ask()
            clock = w.now + WEEK - 15
            c.sync(1, seconds=WEEK, high_score=1000000, best_score_rank=8, full_combo_cnt=1,
                   dondaful_combo_cnt=1, crown='dondaful', highscore_datetime=iso(clock) if exact else None)
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        expected = [(CHART, 'goal', ANCHOR, True)]
        awards = [(ANCHOR, 10, 10)]
        if exact:
            expected.append((CHART, 'goal', ANCHOR + 2 * WEEK, True))
        if restore or exact:
            # Preserve past payments, even if a new claim would be unprovable.
            awards.append((ANCHOR + 2 * WEEK, 20, 20))
        self.assertEqual(self.facts(c), expected)
        self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY week"), awards)
        self.assertEqual(c.sql("SELECT occurred_at FROM practice_event e WHERE kind='growth-crown' AND "
                               + practice_revision.current()), [(clock,)] if exact else [])
        self.assertEqual([(item.pb_before, item.pb_after, item.pb_delta) for item in c.experiences()
                          if item.pb_after == 1000000], [(960000, 1000000, 40000)] if exact else [])
        self.assertEqual(self.repeat(c, paid)['gold_pass'], len(expected))

    def test_the_original_pass_survives_a_drop_before_a_verified_gold(self):
        for restore in (False, True):
            with self.subTest(restore=restore):
                self.precise_case(restore)

    def precise_case(self, restore):
        c = self.opened('wahlap', score(1))
        w = c.w
        c.sync(1, high_score=910000, highscore_datetime=iso(w.now + 285))
        first = w.fx.publication['commitId']
        c.sync(1, seconds=WEEK, high_score=889000, highscore_datetime=iso(w.now + WEEK - 15))
        with self.interrupt(w) if restore else nullcontext():
            c.ask()
            c.sync(1, seconds=WEEK, high_score=960000, highscore_datetime=iso(w.now + WEEK - 15))
            last = w.fx.publication['commitId']
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        self.assertCountEqual(self.facts(c), [(CHART, 'goal', ANCHOR, False),
                                              (CHART, 'gold', ANCHOR + 2 * WEEK, True)])
        self.assertCountEqual(c.sql("SELECT publication FROM practice_event e WHERE kind='play' AND "
                                    + practice_revision.current()), [(first,), (last,)])
        self.assertCountEqual([(e.pb_before, e.pb_after, e.pb_delta) for e in c.experiences() if e.pb_delta],
                              [(820000, 910000, 90000), (910000, 960000, 50000)])
        self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward'"), [(10, 10)])
        self.assertEqual(self.repeat(c, paid)['gold_pass'], 1)

    def test_a_recovered_higher_best_and_badge_retire_both_earlier_endpoint_claims(self):
        c = self.opened('wahlap', score(1), crown(1))
        c.sync(1, high_score=952000, best_score_rank=7)
        highest = c.w.fx.publication['commitId']
        c.sync(1, high_score=909000, best_score_rank=5)
        with self.interrupt(c.w):
            c.ask()
            paid = self.credited(c)
        c.sync()
        c.ask()
        self.assertEqual(self.facts(c), [(CHART, 'goal', ANCHOR, True)])
        self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward'"), [(10, 10)])
        for kind in ('growth-pb', 'growth-flag'):
            self.assertEqual(c.sql("SELECT publication FROM practice_event e WHERE kind=? AND "
                                   + practice_revision.current(), kind), [(highest,)])
        self.assertEqual([(e.pb_before, e.pb_after) for e in c.experiences() if e.pb_delta], [(820000, 952000)])
        self.assertEqual(self.repeat(c, paid)['score'], 1)
