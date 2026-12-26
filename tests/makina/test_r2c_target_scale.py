"""Delivery and settlement timing must not change awards from the same score history."""
import json
import os
import tempfile
import unittest

from experience import World, iso
from test_native import action
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import continuous_evidence, endpoint_recovery, evidence, goal_rewards, practice_revision
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.service import sync_sheet_delivery


DAY = 86400


def start(c, rows, *, score=899590):
    w = c.w
    w.now = ANCHOR + DAY
    w.rows = [dict(song_no=i, level=4, stage_cnt=8, high_score=score, best_score_rank=4, clear_cnt=1,
                   full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now - 600))
              for i in range(1, rows + 1)]
    w.publish(w.now - 60)


def issue(w, cards, *, registered):
    w.fx.offer(cards)
    w.deliver()
    if registered:
        sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)


def long_chain(c, mode):
    """Two real updates embedded in 33 complete, independently committed score versions."""
    w = c.w
    start(c, 2)
    issue(w, [action(1)], registered=mode == 'registered')
    if mode == 'immediate':
        c.ask()
    expected = []
    for day in range(1, 34):
        if day in (2, 10):
            c.sync(1, seconds=DAY, high_score=901000 if day == 2 else 952000)
            week = ANCHOR if day == 2 else ANCHOR + WEEK
            expected.append((w.fx.publication['commitId'], week))
            if mode == 'immediate':
                c.ask()
        else:
            c.sync(seconds=DAY)
    c.ask()
    c.assertEqual(c.sql("SELECT publication,reward_week FROM practice_event WHERE kind='play' ORDER BY id"), expected)
    c.assertEqual(c.sql("SELECT publication,reward_week FROM practice_event WHERE kind='growth-pb' ORDER BY id"), expected)
    c.assertEqual(c.sql("SELECT kind,reward_week,COUNT(*) FROM practice_event WHERE kind IN ('goal','gold') "
                        "GROUP BY kind,reward_week ORDER BY reward_week"),
                  [('goal', ANCHOR, 2), ('gold', ANCHOR + WEEK, 1)])
    c.assertEqual(c.sql("SELECT week,slot,growth FROM weekly_reward_opportunity ORDER BY week"),
                  [(ANCHOR, 1, 8), (ANCHOR + WEEK, 1, 8)])
    c.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY week"),
                  [(ANCHOR, 6, 6), (ANCHOR + WEEK, 4, 4)])
    c.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'), [(25, 25, 2)])
    for table in ('practice_pending_goal', 'practice_evidence_gap'):
        c.assertEqual(c.scalar(f'SELECT COUNT(*) FROM {table}'), 0)
    paid = c.sql('SELECT * FROM reward ORDER BY id')
    facts = c.sql('SELECT * FROM practice_event ORDER BY id')
    c.ask()
    c.sync()
    c.ask()
    c.assertEqual(c.sql('SELECT * FROM reward ORDER BY id'), paid)
    c.assertEqual(c.sql('SELECT * FROM practice_event ORDER BY id'), facts)
    return audit.ProgressAudit.assert_history(c)


def first_standing(c, mode, *, repeat_only=False, long=False):
    """Absent or overlapping clocks can prove standing. Only a later change can earn gold."""
    w = c.w
    start(c, 1)
    c.ask()
    c.sync()
    issue(w, [action(1)], registered=mode == 'registered')
    if mode in ('immediate', 'repair'):
        c.ask()
    undated = {'update_datetime': None} if w.fx.source == 'wahlap' else {}
    c.sync(1, seconds=DAY, high_score=945000 if repeat_only else 901000, **undated)
    if mode == 'immediate':
        c.ask()
    # A second variation crosses the usual in-memory history bound. Keep
    # the last two consecutive source reads so we can check the gold week
    # independently of the settlement's choice of a prior observation.
    adjacent = []
    if long:
        for day in range(31):
            c.sync(seconds=DAY)
            if day >= 29:
                with w.fx.reader.grant(w.fx.actor) as grant:
                    adjacent.append(evidence.capture_many(grant, ('song:1:course:4',))['song:1:course:4'])
    week = ANCHOR + (4 * WEEK if long else 0)
    c.sync(1, seconds=DAY, high_score=945000)
    if mode == 'repair':
        with interrupted_history(w):
            c.ask()
            c.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 1)
            c.assertEqual(c.scalar("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), 0)
            original = c.sql("SELECT id,detail FROM practice_event WHERE kind='goal' AND reward_week IS NULL")
            c.assertEqual(len(original), 1)
        c.sync()
    c.ask()
    c.ask()
    c.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 0)
    if mode == 'repair':
        c.assertEqual(c.sql('SELECT id,detail FROM practice_event WHERE id=?', original[0][0]), original)
    rows = c.sql('SELECT id,spec,baseline,started_at FROM practice_target')
    (target, raw, baseline, issued), = [row for row in rows if json.loads(row[1])['category'] == 'score_growth']
    spec, base = json.loads(raw), json.loads(baseline)
    # Use the verified adjacent pair even when the older provisional receipt
    # retained a more distant baseline for the same last play.
    calls = sorted((json.loads(item) for item, in c.sql("SELECT detail FROM practice_event WHERE kind='play'")),
                   key=lambda item: item['current_observation']['sequence'])
    first, second = calls
    before, after = evidence.advance(base, first['current_observation']), second['current_observation']
    c.assertEqual(c.scalar("SELECT reward_week FROM practice_event WHERE kind='play' AND publication=?",
                           before['publication']), None if undated else ANCHOR)
    c.assertIsNone(continuous_evidence.attendance(base, first['current_observation'], issued, w.now))
    c.assertTrue(endpoint_recovery.standing(spec, base, before, issued, w.now))
    lower = evidence.advance(*adjacent) if adjacent else before
    play = continuous_evidence.attendance(lower, after, issued, w.now)
    c.assertEqual(play['reward_week'], week)
    c.assertEqual(goal_rewards.upgraded(spec, lower, after), not repeat_only)
    expected = [('goal', before['publication'], None)]
    if not repeat_only:
        expected.append(('gold', after['publication'], week))
    c.assertEqual(c.sql('SELECT kind,publication,reward_week FROM practice_event e WHERE target_id=? AND '
                        + practice_revision.current() + ' ORDER BY e.id', target), expected)
    c.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"),
                  [] if repeat_only else [(week, 4, 4)])
    prior = long and w.fx.source == 'hiroba'
    amount = 5 + (0 if repeat_only else 4) + (5 if prior else 0)
    c.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'), [(amount, amount, int(prior))])
    return audit.ProgressAudit.assert_history(c)


def after_gold(c, mode):
    """After a verified non-specialist gold the next play is independent on either path."""
    w = c.w
    start(c, 1)
    c.ask()
    c.sync()
    issue(w, [action(1)], registered=mode == 'registered')
    c.sync(seconds=180)  # Hiroba's next interval now starts strictly after delivery.
    if mode == 'immediate':
        c.ask()
    for score in (901000, 945000, 955000):
        c.sync(1, seconds=DAY, high_score=score)
        if mode == 'immediate':
            c.ask()
    c.ask()
    c.ask()
    c.assertEqual(c.count("kind='play'"), 3)
    c.assertEqual(c.count("kind='gold'"), 1)
    c.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward'"), [(10, 10)])
    c.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'), [(15, 15, 0)])
    bound = c.sql("SELECT spec FROM practice_event WHERE kind='play' AND publication<>?", w.fx.publication['commitId'])
    c.assertEqual([json.loads(raw)['action']['actionId'] for raw, in bound], ['a1', 'a1'])
    origins = {kind: json.loads(raw).get('origin') for kind, raw in c.sql(
        'SELECT kind,spec FROM practice_event WHERE publication=?', w.fx.publication['commitId'])}
    c.assertEqual(origins, {'play': 'self', 'growth-pb': 'self'})
    return audit.ProgressAudit.assert_history(c)


class TargetScale(unittest.TestCase):
    def case(self, source):
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']))
        c = practice.Practice()
        c.w = World(folder, source=source, empty=True, delivered=False)
        return c

    def test_oldest_ordinary_and_gold_use_their_real_source_weeks(self):
        for source in ('wahlap', 'hiroba'):
            expected = long_chain(self.case(source), 'immediate')
            for mode in ('registered', 'interrupted'):
                with self.subTest(source=source, mode=mode):
                    self.assertEqual(long_chain(self.case(source), mode), expected)

    def test_unknown_pass_week_does_not_consume_a_later_provable_gold(self):
        for source in ('wahlap', 'hiroba'):
            for repeat_only in (False, True):
                expected = first_standing(self.case(source), 'immediate', repeat_only=repeat_only)
                for mode in ('registered', 'interrupted', 'repair'):
                    with self.subTest(source=source, mode=mode, repeat_only=repeat_only):
                        self.assertEqual(first_standing(self.case(source), mode, repeat_only=repeat_only), expected)

    def test_retired_goal_does_not_relabel_the_next_play_in_a_backlog(self):
        for source in ('wahlap', 'hiroba'):
            expected = after_gold(self.case(source), 'immediate')
            for mode in ('registered', 'interrupted'):
                with self.subTest(mode=mode, source=source):
                    self.assertEqual(after_gold(self.case(source), mode), expected)

    def test_a_later_gold_in_another_month_tracks_the_actual_upgrade_interval(self):
        for source in ('wahlap', 'hiroba'):
            expected = first_standing(self.case(source), 'immediate', long=True)
            for mode in ('interrupted', 'repair'):
                with self.subTest(source=source, mode=mode):
                    self.assertEqual(first_standing(self.case(source), mode, long=True), expected)
