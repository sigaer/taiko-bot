"""Two active bindings may share a physical score but never a goal receipt."""
from contextlib import contextmanager
import unittest

import test_r2c_practice as practice
from test_r2b_goals import crown, score
from test_r2c_final_parity import interrupted_history
from taiko_bot.makina import goal_rewards, progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class Interruptions(unittest.TestCase):
    def pair(self, *, now=ANCHOR + WEEK - 3000):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2, now=now)
        first, second = w.fx.actor, 'qq_official:interruption'
        w.fx.state.records.append((2, second, w.fx.player, 1, 1, w.fx.source, 0))
        self.visit(c, first, second)
        return c, first, second

    @staticmethod
    def visit(c, *actors):
        for actor in actors:
            c.w.fx.actor = actor
            c.ask()

    def offer(self, c, actor, card):
        w = c.w
        w.fx.actor = actor
        w.fx.offer([card])
        w.deliver()
        c.ask()

    def goals(self, c):
        with c.w.engine.ledger.snapshot() as tx:
            return {v['target']: v['week'] for v in goal_rewards.facts(tx, c.w.fx.player)}

    def test_both_bindings_restore_their_goal_after_the_same_interruption(self):
        for score_first in (True, False):
            with self.subTest(score_first=score_first):
                c, first, second = self.pair()
                self.offer(c, first, dict(score(1), actionId='pb-1'))
                c.sync(seconds=60)
                self.offer(c, second, dict(crown(1), actionId='fc-1'))
                score_id, crown_id = [row[0] for row in c.sql(
                    "SELECT id FROM practice_target WHERE json_extract(spec,'$.category')<>'replay' ORDER BY id")]
                c.sync(1, high_score=915000, best_score_rank=5, full_combo_cnt=1, crown='gold')
                c.sync(1, seconds=4000, high_score=925000)
                actors = (first, second) if score_first else (second, first)
                with interrupted_history(c.w):
                    self.visit(c, *actors)
                    self.assertEqual(self.goals(c), {score_id: None, crown_id: None})
                    self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                # Only an authorized return of the issuer can locate that goal.
                self.visit(c, actors[0])
                self.assertEqual(self.goals(c), {score_id: ANCHOR if score_first else None,
                                                  crown_id: None if score_first else ANCHOR})
                self.visit(c, actors[1])
                c.sync()
                self.visit(c, *actors, *actors)
                self.assertEqual(self.goals(c), {score_id: ANCHOR, crown_id: ANCHOR})
                self.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward' "
                                       "GROUP BY week"), [(ANCHOR, 12, 12)])
                self.assertEqual(c.sql("SELECT week,slot,growth FROM weekly_reward_opportunity ORDER BY week"),
                                 [(ANCHOR, 1, 8), (ANCHOR + WEEK, 1, 8)])
                self.assertEqual(c.count("kind='play'"), 2)
                self.assertFalse(c.sql("SELECT 1 FROM practice_evidence_gap"))
                with c.w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))

    def test_restored_counter_reset_constrains_later_goal_and_independent_plays_equally(self):
        for restore in ('same', 'newer', 'with-next'):
            with self.subTest(restore=restore):
                c, issuer, _ = self.pair(now=ANCHOR + 600)
                self.offer(c, issuer, score(1))
                c.sync(1, 2, stage_cnt=12, high_score=835000)
                c.sync(1, 2, stage_cnt=8, high_score=850000, seconds=WEEK)
                with interrupted_history(c.w):
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 0)
                    if restore == 'newer':
                        c.sync()
                        c.ask()
                if restore != 'with-next':
                    c.ask()
                c.sync(1, 2, stage_cnt=9, high_score=875000, seconds=WEEK)
                c.ask()
                c.sync(1, 2, stage_cnt=12, high_score=895000)
                c.ask()
                self.assertEqual(c.sql("SELECT chart,reward_week FROM practice_event WHERE kind='play' "
                                       "ORDER BY chart"), [('song:1:course:4', ANCHOR), ('song:2:course:4', ANCHOR)])
                self.assertFalse(c.sql("SELECT 1 FROM reward WHERE kind='GoalReward'"))
                self.assertEqual(c.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week"),
                                 [(ANCHOR, 2)])
                # Once the witnessed floor has been reached, both 12 -> 13
                # transitions are valid. Only the signed score reaches a goal.
                c.sync(1, 2, high_score=915000)
                c.ask()
                c.ask()
                self.assertEqual(c.count("kind='play'"), 4)
                self.assertEqual(c.count("kind='growth-pb'"), 4)
                self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [(ANCHOR + 2 * WEEK, 6, 6)])
                self.assertEqual(c.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week "
                                       "ORDER BY week"), [(ANCHOR, 2), (ANCHOR + 2 * WEEK, 2)])
                with c.w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))

    def test_the_other_binding_can_disprove_a_pb_endpoint_but_only_the_issuer_can_locate_its_gold(self):
        c, original, observer = self.pair(now=ANCHOR + 600)
        self.offer(c, original, score(1))
        target = c.scalar("SELECT id FROM practice_target WHERE json_extract(spec,'$.category')='score_growth'")
        # The attempt count never falls. Only the hidden PB contradicts
        # the provisional current standing after the interruption.
        c.sync(1, stage_cnt=9, high_score=959000)
        c.sync(1, stage_cnt=10, high_score=915000, seconds=WEEK)
        with interrupted_history(c.w):
            self.visit(c, original)
            self.assertEqual(self.goals(c), {target: None})
        self.visit(c, observer)
        self.assertFalse(self.goals(c))
        self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_evidence_gap"), 1)
        self.visit(c, original, observer, original)
        self.assertEqual(self.goals(c), {target: ANCHOR})
        self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"),
                         [(ANCHOR, 10, 10)])
        self.assertFalse(c.sql("SELECT 1 FROM practice_evidence_gap"))
        with c.w.engine.ledger.snapshot() as tx:
            self.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))

    def test_later_disproof_cannot_create_two_more_weekly_bonuses(self):
        import test_r2c_progress_audit as audit

        for endpoint in (850000, 915000):
            with self.subTest(endpoint=endpoint):
                c, issuer, _ = self.pair(now=ANCHOR + 600)
                self.offer(c, issuer, score(1))
                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=9, high_score=endpoint, seconds=WEEK)
                with interrupted_history(c.w):
                    c.ask()
                    paid = c.sql('SELECT * FROM reward ORDER BY id')
                    numbers = c.sql('SELECT number FROM personal_memory ORDER BY number')
                # The restored observation proves a higher count in week
                # one. The purported ninth attempt in week two is a reset.
                c.ask()
                c.sync(1, 2, stage_cnt=10, high_score=955000, seconds=WEEK)
                c.ask()
                c.ask()
                self.assertTrue(set(paid) <= set(c.sql('SELECT * FROM reward ORDER BY id')))
                self.assertTrue(set(numbers) <= set(c.sql('SELECT number FROM personal_memory')))
                self.assertFalse(c.sql("SELECT week,exp FROM reward WHERE entitlement='continuous/weekly/two_weeks'"))
                self.assertFalse(self.goals(c))
                self.assertEqual(sorted((e.chart, e.play_week) for e in c.experiences()),
                                 [('song:1:course:4', ANCHOR), ('song:2:course:4', ANCHOR + 2 * WEEK)])
                counts = audit.ProgressAudit.assert_history(c)
                self.assertEqual((counts['practice'], counts['score']), (2, 2))

    def test_binding_during_archive_outage_keeps_the_floor_but_cannot_claim_the_older_play(self):
        for removed in (True, False):
            with self.subTest(removed=removed):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                c.ask()
                first, second = w.fx.actor, 'qq_official:join_during_gap'
                c.sync(1, 2, stage_cnt=12, high_score=835000)
                c.sync(1, 2, stage_cnt=8, high_score=850000, seconds=WEEK)
                with interrupted_history(w):
                    c.ask()
                    if removed:
                        w.fx.state.records.clear()
                    w.fx.state.records.append((2, second, w.fx.player, 1, 1, w.fx.source, 0))
                    self.visit(c, second)
                    self.assertFalse(c.sql("SELECT 1 FROM practice_event"))
                if not removed:
                    self.visit(c, first)
                c.sync(1, 2, stage_cnt=9, high_score=915000, seconds=WEEK)
                self.visit(c, second)
                expected = [] if removed else [(ANCHOR, 2)]
                self.assertEqual(c.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week"),
                                 expected)
                self.assertFalse(c.experiences())
                c.sync(1, 2, stage_cnt=12)
                c.ask()
                self.assertFalse(c.experiences())
                c.sync(1, 2, high_score=925000)
                c.ask()
                self.assertEqual([(e.play_week, e.pb_delta) for e in c.experiences()],
                                 [(ANCHOR + 2 * WEEK, 10000)] * 2)
                self.assertEqual(c.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week "
                                       "ORDER BY week"), [*expected, (ANCHOR + 2 * WEEK, 2)])
                self.assertEqual(c.count("kind='play'"), 2 if removed else 4)
                self.assertFalse(c.sql("SELECT 1 FROM practice_target"))

    def test_later_checkpoint_cannot_forget_a_restored_counter_floor(self):
        for replace in (False, True):
            with self.subTest(replace=replace):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                c.ask()
                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(w):
                    c.ask()
                    if replace:
                        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
                        c.ask()
                    # A second independent missing parent is queued while
                    # the attempt count of chart 1 is still in dispute.
                    c.sync(2, stage_cnt=12, high_score=835000)
                    c.sync(2, stage_cnt=8, high_score=850000)
                    with interrupted_history(w):
                        c.ask()
                c.ask()
                c.sync()
                c.ask()
                c.sync(1, 2, stage_cnt=9, high_score=915000, seconds=WEEK)
                c.ask()
                known = ['song:2:course:4'] if replace else ['song:1:course:4', 'song:2:course:4']
                self.assertEqual(c.sql("SELECT chart,reward_week FROM practice_event WHERE kind='play' "
                                       "ORDER BY chart"), [(chart, ANCHOR) for chart in known])
                c.sync(1, 2, stage_cnt=12)
                c.ask()
                c.sync(1, 2, high_score=925000)
                c.ask()
                self.assertEqual(c.sql("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week "
                                       "ORDER BY week"), [(ANCHOR, len(known)), (ANCHOR + WEEK, 2)])
                self.assertEqual(c.count("kind='play'"), len(known) + 2)

    def test_all_available_pages_are_checked_before_settling_a_new_goal(self):
        for bind_again, expected in (((), 2), ((1,), 1), ((1, 2), 0)):
            with self.subTest(bind_again=bind_again):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                c.ask()

                def change_binding(index):
                    c.ask()
                    if index in bind_again:
                        other = 'qq_official:interruption' if index == 1 else 'onebot_v11:100000'
                        w.fx.state.records = [(index + 1, other, w.fx.player, 1, 1, w.fx.source, 0)]
                        self.visit(c, other)

                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(w):
                    change_binding(1)
                    c.sync(2, stage_cnt=12, high_score=835000)
                    c.sync(2, stage_cnt=8, high_score=850000)
                    with interrupted_history(w):
                        change_binding(2)
                        self.offer(c, w.fx.actor, score(1))
                # Two missing parents return together. Do not spend a slot
                # now, then "discover" the disproof on the next publication.
                c.sync(1, 2, stage_cnt=9, high_score=915000, seconds=WEEK)
                c.ask()
                self.assertFalse(self.goals(c))
                self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                self.assertEqual(c.sql('SELECT week FROM weekly_reward_opportunity'), [(ANCHOR,)] * expected)
                c.sync(1, 2, stage_cnt=12, high_score=915000)
                c.ask()
                self.assertFalse(self.goals(c))
                self.assertEqual(c.count("kind='play'"), expected)
                c.sync(1, 2, stage_cnt=13, high_score=915000)
                c.ask()
                self.assertFalse(self.goals(c))
                self.assertEqual(c.count("kind='play'"), expected + 2)
                self.assertEqual(c.sql('SELECT week FROM weekly_reward_opportunity ORDER BY week'),
                                 [(ANCHOR,)] * expected + [(ANCHOR + WEEK,)] * 2)
                with w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))

    def test_rotating_the_chart_cursor_cannot_erase_a_disproved_goal_baseline(self):
        for first in (True, False):
            with self.subTest(first=first):
                c, a, b = self.pair(now=ANCHOR + 600)
                self.offer(c, a, dict(crown(1), actionId='before-gap'))
                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(c.w):
                    self.visit(c, a, b)
                    self.offer(c, b, dict(score(1), actionId='during-gap'))
                order = (a, b) if first else (b, a)
                self.visit(c, *order)
                for stage in (9, 12, 13):
                    c.sync(1, stage_cnt=stage, high_score=915000, seconds=WEEK)
                    self.visit(c, b, a, b)
                    self.assertFalse(self.goals(c))
                    self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                    self.assertEqual(c.count("kind='play'"), 2 if stage == 13 else 1)
                self.assertEqual(c.sql('SELECT week FROM weekly_reward_opportunity ORDER BY week'),
                                 [(ANCHOR,), (ANCHOR + 3 * WEEK,)])
                # The original FC target can still be earned on a verified
                # transition. The other binding cannot borrow its credit.
                c.sync(1, full_combo_cnt=1, crown='gold')
                self.visit(c, b)
                self.assertFalse(self.goals(c))
                self.visit(c, a, b, a)
                crown_id = c.scalar("SELECT id FROM practice_target WHERE json_extract(spec,'$.category')='crown' "
                                    "AND json_extract(spec,'$.predicate.kind')='full_combo'")
                self.assertEqual(self.goals(c), {crown_id: ANCHOR + 3 * WEEK})
                self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [(ANCHOR + 3 * WEEK, 12, 12)])
                self.assertEqual(c.count("kind='play'"), 3)
                with c.w.engine.ledger.snapshot() as tx:
                    fact, = goal_rewards.facts(tx, c.w.fx.player)
                    self.assertEqual((fact['target'], fact['level'], fact['gold']), (crown_id, 'stretch', False))
                    self.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))

    def test_a_new_receipt_at_the_recovered_floor_is_valid_for_the_next_real_play(self):
        for stage in (11, 12, 13):
            with self.subTest(stage=stage):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=1)
                c.ask()
                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(w):
                    c.ask()
                    c.sync(1, stage_cnt=stage, high_score=875000)
                    c.ask()
                # The new recommendation uses an actual later capture. A
                # return to the known count is not a play, but does restore
                # a baseline for its subsequent verified improvement.
                self.offer(c, w.fx.actor, score(1))
                self.assertFalse(self.goals(c))
                self.assertEqual(c.sql("SELECT json_extract(baseline,'$.record.stage_cnt') FROM practice_target "
                                       "WHERE json_extract(spec,'$.category')='score_growth'"),
                                 [(stage,)] if stage >= 12 else [])
                c.sync(1, high_score=915000)
                c.ask()
                self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"),
                                 [(6,)] if stage >= 12 else [])

    @contextmanager
    def during_outage(self, replace):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2)
        c.ask()
        c.sync(1, 2, stage_cnt=12, high_score=835000)
        c.sync(1, 2, stage_cnt=8, high_score=850000)
        with interrupted_history(w):
            c.ask()
            if replace:
                second = 'qq_official:goal_during_gap'
                w.fx.state.records = [(2, second, w.fx.player, 1, 1, w.fx.source, 0)]
                self.visit(c, second)
            self.offer(c, w.fx.actor, score(1))
            yield c

    def test_goal_signed_during_outage_cannot_use_a_disproved_baseline_after_recovery(self):
        for replace in (True, False):
            for recover in ('before', 'with-next'):
                with self.subTest(replace=replace, recover=recover):
                    with self.during_outage(replace) as c:
                        self.assertFalse(self.goals(c))
                    if recover == 'before':
                        c.ask()
                    for stage in (9, 12, 13):
                        c.sync(1, 2, stage_cnt=stage, high_score=915000, seconds=WEEK)
                        c.ask()
                        c.ask()
                        self.assertFalse(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"))
                        self.assertFalse(self.goals(c), stage)
                        # The 13th attempt is verifiable. Its unchanged PB does
                        # not prove the score target or a new personal best.
                        extra = 2 if stage == 13 else 0
                        baseline = 0 if replace else 2
                        self.assertEqual(c.count("kind='play'"), baseline + extra)
                        self.assertEqual(c.count("kind='growth-pb'"), baseline)
                        self.assertEqual(c.sql('SELECT week FROM weekly_reward_opportunity WHERE week>?', ANCHOR),
                                         [(ANCHOR + 3 * WEEK,)] * extra)

    def test_an_already_paid_result_is_preserved_but_disproved_even_when_it_was_gold(self):
        import test_r2c_progress_audit as audit

        for replace in (True, False):
            for score_at_nine in (915000, 959000):
                with self.subTest(replace=replace, score_at_nine=score_at_nine):
                    with self.during_outage(replace) as c:
                        c.sync(1, 2, stage_cnt=9, high_score=score_at_nine, seconds=WEEK)
                        c.ask()
                        paid = c.sql('SELECT * FROM reward ORDER BY id')
                        self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"),
                                         [(6 if score_at_nine == 915000 else 10,)])
                        self.assertTrue(self.goals(c))
                    # The original issuer's own cursor did not lose a page.
                    # Its disproof is visible only on the independent cursor.
                    self.assertFalse(c.sql("SELECT 1 FROM practice_evidence_gap"))
                    c.ask()
                    c.sync(1, 2, stage_cnt=10, high_score=973000, seconds=WEEK)
                    c.ask()
                    self.assertTrue(set(paid) <= set(c.sql('SELECT * FROM reward ORDER BY id')))
                    self.assertFalse(self.goals(c))
                    self.assertFalse(c.sql("SELECT week FROM reward WHERE entitlement='continuous/weekly/two_weeks'"))
                    self.assertEqual(c.sql("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), [(1,)])
                    counts = audit.ProgressAudit.assert_history(c)
                    valid = 0 if replace else 2
                    self.assertEqual((counts['practice'], counts['score'], counts['gold_pass']), (valid, valid, 0))

    def test_late_recovery_when_the_count_has_already_returned_to_or_passed_the_floor(self):
        for replace, through in ((False, 12), (True, 13), (False, 14)):
            with self.subTest(replace=replace, through=through):
                with self.during_outage(replace) as c:
                    for stage in (9, 12, 13, 14):
                        if stage <= through:
                            c.sync(1, stage_cnt=stage, high_score=915000, seconds=WEEK)
                            c.ask()
                    self.assertTrue(self.goals(c))
                    paid = c.sql('SELECT * FROM reward ORDER BY id')
                c.ask()
                c.ask()
                self.assertFalse(self.goals(c))
                self.assertTrue(set(paid) <= set(c.sql('SELECT * FROM reward ORDER BY id')))
                self.assertFalse(any(e.goal for e in c.experiences()))
                later = sorted(e.play_week for e in c.experiences() if e.play_week and e.play_week > ANCHOR)
                self.assertEqual(later, [ANCHOR + week * WEEK for week in range(3, through - 9)])
                with c.w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))

    def test_revoke_before_restoration_cannot_leave_the_false_week_in_the_bonus_chain(self):
        for enrolled in ('before', 'during', 'after', 'ack-first'):
            with self.subTest(enrolled=enrolled):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                c.ask()
                a, b = w.fx.actor, 'qq_official:replacement'
                binding = (2, b, w.fx.player, 1, 1, w.fx.source, 0)
                if enrolled == 'before':
                    w.fx.state.records.append(binding)
                    self.visit(c, b, a)
                c.sync(1, stage_cnt=12, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(w):
                    c.ask()
                    self.offer(c, a, score(1))
                    c.sync(1, stage_cnt=9, high_score=959000, seconds=WEEK)
                    c.ask()
                    self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"), [(10,)])
                    paid = c.sql('SELECT * FROM reward ORDER BY id')
                    w.fx.state.records = [binding]
                    if enrolled == 'during':
                        self.visit(c, b)
                if enrolled == 'ack-first':
                    self.ack_after_read_before_write(w, b)
                self.visit(c, b)
                c.sync(2, stage_cnt=9, high_score=950000, seconds=WEEK)
                self.visit(c, b, b)
                self.assertTrue(set(paid) <= set(c.sql('SELECT * FROM reward ORDER BY id')))
                self.assertFalse(c.sql("SELECT week FROM reward WHERE entitlement='continuous/weekly/two_weeks'"))
                self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward'"), [(10,)])
                expected = [(ANCHOR,)] if enrolled == 'before' else []
                self.assertEqual(sorted((e.play_week,) for e in c.experiences()),
                                 [*expected, (ANCHOR + 2 * WEEK,)])
                self.assertFalse(self.goals(c))
                with w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))

    def ack_after_read_before_write(self, w, actor):
        from taiko_bot.makina import growth_sync, practice_changes
        from taiko_bot.makina.reward_weeks import week_start

        w.fx.actor = actor
        w.fx.offer([crown(2)])
        w.deliver()
        with w.fx.reader.grant(actor) as grant:
            with w.engine.ledger.snapshot() as tx:
                anchor = practice_changes.cursor(tx, grant)
                self.assertIsNone(anchor)
            prepared = practice_changes.prepare(grant, anchor, w.now)
            w.engine.sync_sheet_delivery(grant, now=w.now)
            with w.engine.ledger.transaction() as tx:
                self.assertIsNotNone(practice_changes.cursor(tx, grant))
                current = growth_sync.cursor(tx, w.fx.player)
                growth_sync.synchronize(tx, grant, current, week_start(w.now), w.now, w.engine.rules,
                                        w.engine.policy, changes=prepared)
                self.assertEqual(tx.execute("SELECT COUNT(*) FROM makina_setting "
                                            "WHERE name LIKE 'practice.anchor.%'").fetchone()[0], 2)
                grant.verify()

    def test_first_delivery_during_a_gap_honors_a_known_pre_rebind_count(self):
        from unittest.mock import patch
        from taiko_bot.makina import practice_windows

        for separate_ack in (True, False):
            with self.subTest(separate_ack=separate_ack):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                c.ask()
                c.sync(1, stage_cnt=12, high_score=835000)
                c.ask()
                c.sync(2, high_score=835000)
                c.sync(1, stage_cnt=8, high_score=850000)
                with interrupted_history(w):
                    actor = 'qq_official:receipt_only'
                    w.fx.state.records = [(2, actor, w.fx.player, 1, 1, w.fx.source, 0)]
                    w.fx.actor = actor
                    w.fx.offer([score(1)])
                    w.deliver()
                    with patch.object(practice_windows, 'read', wraps=practice_windows.read) as read:
                        if separate_ack:
                            with w.fx.reader.grant(actor) as grant:
                                w.engine.sync_sheet_delivery(grant, now=w.now)
                        else:
                            c.ask()
                        read.assert_called_once()
                    c.ask()
                    self.assertFalse(c.sql("SELECT 1 FROM practice_target"))
                    self.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_delivery_sync"), 1)
                    self.assertEqual(c.scalar("SELECT COUNT(*) FROM makina_setting "
                                              "WHERE name LIKE 'practice.anchor.%'"), 2)
                    c.sync(1, stage_cnt=9, high_score=915000, seconds=WEEK)
                    c.ask()
                    self.assertFalse(c.sql("SELECT week FROM reward WHERE kind='GoalReward'"))
                    self.assertEqual(c.count("kind='play'"), 1)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 1)
                self.assertFalse(c.experiences())
                c.sync(1, stage_cnt=12, high_score=915000)
                c.ask()
                c.sync(1, stage_cnt=13, high_score=925000)
                c.ask()
                self.assertEqual([(e.chart, e.pb_delta) for e in c.experiences()], [('song:1:course:4', 10000)])
                self.assertEqual(c.count("kind='play'"), 2)
                with w.engine.ledger.snapshot() as tx:
                    self.assertTrue(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))

    def test_recovered_bounds_reuse_prepared_edges_and_scope_the_intervening_read(self):
        from unittest.mock import patch
        from taiko_bot.makina import practice_changes, practice_windows

        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2)
        c.ask()
        c.sync(1, stage_cnt=12, high_score=835000)
        c.sync(1, stage_cnt=8, high_score=850000)
        with interrupted_history(w):
            c.ask()
            c.sync(1, 2, high_score=865000)
            c.ask()
        c.sync(1, 2, high_score=875000)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
            raw = practice_changes.cursor(tx, grant)
            changes = practice_changes.prepare(grant, raw, w.now)
            with patch.object(practice_windows, 'read', wraps=practice_windows.read) as read:
                repair = practice_changes.recovered_cautions(grant, changes)
                self.assertIsNotNone(repair)
                self.assertFalse(repair.negative_only)
                self.assertEqual((repair.start, repair.end), (grant.sequence - 4, grant.sequence - 2))
                self.assertEqual([item['record']['stage_cnt'] for _, item in repair.edges], [12, 8])
                self.assertEqual([(before['counterFloor']['stage_cnt'], item['record']['stage_cnt'])
                                  for before, item in repair.following()], [(12, 9), (12, 10)])
                self.assertEqual({item['chart'] for _, item in repair.following()}, {'song:1:course:4'})
                current = repair.edges[-1][1]
                self.assertNotIn('counterFloor', current)
                self.assertEqual(repair.constrain(current)['counterFloor']['stage_cnt'], 12)
                self.assertNotIn('counterFloor', current)
                foreign = dict(current, binding='different')
                self.assertIs(repair.constrain(foreign), foreign)
                self.assertIs(repair.constrain(repair.edges[0][1]), repair.edges[0][1])
                read.assert_called_once()
                self.assertEqual(read.call_args.kwargs['courses'], {'song:1:course:4'})
                self.assertEqual(read.call_args.args[1]['sequence'], repair.end)
                self.assertEqual(read.call_args.kwargs['end'][0], grant.sequence - 1)
