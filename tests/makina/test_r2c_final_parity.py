"""Compare what actually happened to both the stored progress and a full recomputation."""
from contextlib import contextmanager
from datetime import datetime
from itertools import count
import json
import unittest

from experience import iso
from test_r2b_goals import crown, specialist
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.reward_weeks import SHANGHAI


DAY = 86400


@contextmanager
def interrupted_history(w):
    """Temporarily make just the preceding commit of this synthetic Publication unavailable."""
    with w.fx.reader.grant(w.fx.actor) as grant:
        view = grant._view.parent(max_metadata_bytes=8 * 1024**2)
        path = view.store.commits / (view.manifest['commitId'] + '.json')
    hidden = path.with_suffix('.missing')
    path.rename(hidden)
    try:
        yield
    finally:
        hidden.rename(path)


class FinalParity(unittest.TestCase):
    def opened(self, *, source='wahlap', rows=3, dual=False, now=ANCHOR + 600):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(source=source, rows=rows, now=now)
        c.ask()
        if dual:
            self.a, self.b = w.fx.actor, 'qq_official:parity'
            w.fx.state.records.append((2, self.b, w.fx.player, 1, 1, source, 0))
            w.fx.actor = self.b
            c.ask()
            w.fx.actor = self.a
        return c, w

    def test_independent_gold_clock_from_second_binding_can_change_the_first_memory(self):
        c, w = self.opened(dual=True)
        w.fx.offer([practice.action(1)])
        w.deliver()
        c.ask()
        w.fx.actor = self.b
        c.sync(seconds=60)
        w.fx.offer([specialist(2)])
        w.deliver()
        c.ask()
        w.fx.actor = self.a
        w.rows[0].update(stage_cnt=9, high_score=960000, best_score_rank=5, update_datetime=iso(ANCHOR + 900))
        c.sync(2, seconds=320, high_score=960000, best_score_rank=5,
               update_datetime=iso(ANCHOR + 950), highscore_datetime=iso(ANCHOR + 850))
        c.ask()
        query = "SELECT occurred_at,chart FROM growth_memory WHERE kind='gold'"
        self.assertEqual(c.sql(query), [(ANCHOR + 900, 'song:1:course:4')])
        audit.ProgressAudit.assert_history(c)
        # The later-arriving specialist goal occurred after the known gold. Its independent
        # score interval overlaps it, though the album's upper bound need not change.
        w.fx.actor = self.b
        c.ask()
        at, raw = c.sql("SELECT occurred_at,detail FROM practice_event WHERE kind='goal' "
                        "AND json_extract(spec,'$.category')='specialist'")[0]
        clock = json.loads(raw)['gold_clock']
        self.assertEqual((at, clock['interval_start'], clock['interval_end']),
                         (ANCHOR + 950, ANCHOR + 850, ANCHOR + 950))
        self.assertEqual(c.sql(query), [(None, '')])
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual((counts['practice'], counts['gold_pass']), (2, 2))

    def test_gap_repair_does_not_duplicate_one_play(self):
        c, w = self.opened()
        w.fx.offer([practice.action(1)])
        w.deliver()
        c.ask()
        c.sync(1, high_score=930000)
        played = w.now - 15
        c.sync()  # fresh Publication with exactly the same song data
        with interrupted_history(w):
            c.ask()
            before = c.sql('SELECT id,kind,exp,sand,bond FROM reward ORDER BY id')
            self.assertEqual(c.count("kind='play'"), 1)
            self.assertEqual(c.count("kind='growth-pb'"), 1)
            self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 1)
        c.ask()
        c.sync()
        c.ask()
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual(counts['practice'], 1)
        self.assertEqual(c.sql("SELECT kind,occurred_at FROM practice_event WHERE kind IN ('play','growth-pb') "
                               "ORDER BY kind"), [('growth-pb', played), ('play', played)])
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 0)
        self.assertEqual(c.sql('SELECT id,kind,exp,sand,bond FROM reward ORDER BY id'), before)

        # A genuinely later play is still eligible for the upgrade to gold.
        c.sync(1, high_score=960000)
        c.ask()
        self.assertEqual(c.count("kind='gold'"), 1)
        self.assertEqual(c.count("kind='play'"), 2)
        self.assertEqual(c.count("kind='growth-pb'"), 2)
        self.assertEqual(audit.ProgressAudit.assert_history(c)['practice'], 2)
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)

    def test_one_play_bond_is_independent_of_authorized_platform_order(self):
        for first, late in (('issuer', False), ('other', False), ('other', True)):
            with self.subTest(first=first, late=late):
                c, w = self.opened(dual=True)
                w.fx.offer([specialist(1)])
                w.deliver()
                c.ask()
                c.sync(1, high_score=960000, best_score_rank=5, full_combo_cnt=1, crown='gold')
                w.fx.actor = self.a if first == 'issuer' else self.b
                c.ask()
                if late:
                    w.now += WEEK + 2 * DAY
                    c.ask()
                    self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward'), 2)
                w.fx.actor = self.b if first == 'issuer' else self.a
                c.ask()
                if not late:
                    w.now += WEEK + 2 * DAY
                for actor in (self.a, self.b, self.a):
                    w.fx.actor = actor
                    c.ask()
                counts = audit.ProgressAudit.assert_history(c)
                self.assertEqual((counts['practice'], counts['specialist'], counts['fc']), (1, 1, 1))
                self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
                # One slot, same practice under both bindings, four proven directions.
                # The frozen older guarantee for these four is higher than the new two points.
                self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward WHERE week=?", ANCHOR),
                                 [(15, 15, 3)])

    def test_later_specialist_play_does_not_reprice_the_earlier_self_chosen_slot(self):
        c, w = self.opened()
        c.sync(1, high_score=930000, best_score_rank=5, full_combo_cnt=1, crown='gold')
        c.ask()
        # Same chart and week but a different play, after a new delivery.
        w.fx.offer([specialist(1)])
        w.deliver()
        c.ask()
        c.sync(1, high_score=960000)
        c.ask()
        w.now += WEEK + 2 * DAY
        c.ask()
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual((counts['practice'], counts['specialist'], counts['fc']), (2, 1, 1))
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
        self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward WHERE week=?', ANCHOR), 2)

    def test_a_disputed_pb_and_later_badge_correction_use_the_same_evidence_without_a_target(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                c, w = self.opened()
                w.fx.offer([practice.action(1)])
                w.deliver()
                c.ask()
                # A genuine new play, but the supposedly new high score predates the baseline.
                c.sync(1, 2, high_score=930000, highscore_datetime=iso(w.now - 30))
                if stream:
                    c.ask()
                    self.assertEqual(c.count("kind='growth-pb'"), 0)
                c.sync()
                c.sync(1, 2, best_score_rank=6)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 4)
                self.assertEqual(c.count("kind IN ('growth-flag','growth-pb')"), 0)
                self.assertEqual(audit.ProgressAudit.assert_history(c)['score'], 0)
                c.sync(1, 2, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
                c.ask()
                self.assertEqual(c.count("kind='growth-pb'"), 2)
                self.assertEqual(c.count("kind='growth-flag'"), 2)
                self.assertEqual(audit.ProgressAudit.assert_history(c)['score'], 2)

    def test_sparse_calendar_self_practice_stream_and_backfill_match(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                self.assertEqual(self.calendar(source, True), self.calendar(source, False))

    def calendar(self, source, stream):
        c, w = self.opened(source=source, rows=14)

        def publish(*songs, **changes):
            c.sync(*songs, **changes)
            if stream:
                c.ask()
                audit.ProgressAudit.assert_history(c)

        publish(*range(1, 13))
        publish(1, 13, high_score=850000, best_score_rank=5)
        for week in (1, 3, 4, 5):
            # Both Hiroba observations are in the right week. Leave week 2 entirely empty.
            publish(seconds=ANCHOR + WEEK * week + 600 - w.now)
            publish(1)
            if week == 3:
                publish(1, high_score=911000, crown='gold', full_combo_cnt=1)
        w.now += WEEK + 2 * DAY
        c.ask()
        counts = audit.ProgressAudit.assert_history(c)
        rewards = c.sql("SELECT week,SUM(exp),SUM(sand),SUM(bond) FROM reward GROUP BY week ORDER BY week")
        slots = c.sql("SELECT week,COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                      "GROUP BY week ORDER BY week")
        bonus = c.sql("SELECT week FROM reward WHERE entitlement='continuous/weekly/two_weeks' ORDER BY week")
        badges = c.sql('SELECT achievement_id FROM achievement_unlock ORDER BY 1')
        # The achievement clock means actual unlock, distinct from the first practice.
        first_unlock = ANCHOR + 900 if stream else w.now
        self.assertEqual(c.scalar('SELECT MIN(unlocked_at) FROM achievement_unlock'), first_unlock)
        self.assertEqual(c.scalar("SELECT occurred_at FROM growth_memory WHERE kind='achievement'"), first_unlock)
        moments = c.sql("SELECT kind,occurred_at,chart,item_id FROM growth_memory "
                        "WHERE kind<>'achievement' ORDER BY kind")
        self.assertEqual(c.scalar("SELECT occurred_at FROM growth_memory WHERE kind='practice'"),
                         ANCHOR + 885 if source == 'wahlap' else None)
        self.assertEqual(c.scalar("SELECT chart FROM growth_memory WHERE kind='familiar'"), 'song:1:course:4')
        self.assertEqual([counts[k] for k in ('practice', 'score', 'fc', 'replay')], [19, 2, 1, 13])
        self.assertEqual(c.count("kind='play'"), 19)
        self.assertEqual(c.count("kind='growth-pb'"), 3)
        self.assertEqual(c.count("kind IN ('goal','gold')"), 0)
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), 0)
        self.assertEqual(slots, [(ANCHOR, 13, 12, 100)] + [(ANCHOR + WEEK * n, 1, 1, 8) for n in (1, 3, 4, 5)])
        self.assertEqual(bonus, [(ANCHOR + WEEK * n,) for n in (1, 4, 5)])
        self.assertEqual(rewards, [(ANCHOR, 105, 85, 3), (ANCHOR + WEEK, 10, 10, 1),
                                   (ANCHOR + 3 * WEEK, 5, 5, 2), (ANCHOR + 4 * WEEK, 10, 10, 1),
                                   (ANCHOR + 5 * WEEK, 10, 10, 1)])
        return counts, rewards, slots, bonus, moments, badges

    def test_transiently_missing_receipt_does_not_erase_self_practice_after_it_returns(self):
        c, w = self.opened(rows=3)
        c.sync(1, high_score=850000)
        c.sync(2, high_score=860000)
        with interrupted_history(w):
            c.ask()
            self.assertEqual(c.count(), 0)
            # The gap must not withhold later, individually verified plays.
            c.sync(3, high_score=870000, seconds=WEEK + 2 * DAY)
            c.ask()
            self.assertEqual(c.sql("SELECT chart FROM practice_event WHERE kind='play'"), [('song:3:course:4',)])
            self.assertEqual(c.scalar("SELECT COUNT(*) FROM reward WHERE entitlement='continuous/weekly/two_weeks'"), 0)
        c.sync()
        c.ask()
        c.ask()
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual(c.count("kind='play'"), 3)
        self.assertEqual(counts['practice'], 3)
        self.assertEqual(counts['score'], 3)
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 3)
        self.assertEqual(c.sql('SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week'),
                         [(ANCHOR, 2), (ANCHOR + WEEK, 1)])
        self.assertEqual(c.sql("SELECT week FROM reward WHERE entitlement='continuous/weekly/two_weeks'"),
                         [(ANCHOR + WEEK,)])


class GapComparison(unittest.TestCase):
    """Compare the same authoritative publication chain with and without a temporary interruption."""
    opened = FinalParity.opened

    def signed(self, source, mode, during, after, *, dual=False):
        c, w = self.opened(source=source, dual=dual)
        self.a = w.fx.actor
        w.fx.offer([practice.action(1)])
        w.deliver()
        c.ask()
        # A good capture after issuance gives Hiroba an eligible interval lower bound.
        c.sync()
        c.ask()
        if dual:
            w.fx.actor = self.b
            c.ask()
            w.fx.actor = self.a

        def play(score, *, elapsed=300, stage=None):
            kw = {'highscore_datetime': iso(w.now + elapsed - 15)} if source == 'wahlap' else {}
            if stage is not None:
                kw['stage_cnt'] = stage
            c.sync(1, high_score=score, seconds=elapsed, **kw)

        if mode == 'combined':
            play(960000, stage=10)
        elif mode in ('single', 'identical'):
            play(960000)
        else:
            play(910000)
            play(960000, elapsed=WEEK + 300 if mode == 'cross' else 300)
        if mode == 'identical':
            prior, seq = w.fx.current, w.fx.publication['sequence']
            w.publish(w.now - 5)
            self.assertEqual(w.fx.current, prior)
            self.assertEqual(w.fx.publication['sequence'], seq + 1)
        elif mode != 'split':
            c.sync()  # metadata refreshed but all play counters unchanged

        def visit(order):
            for actor in order:
                w.fx.actor = self.a if actor == 'a' else self.b
                c.ask()

        if during:
            with interrupted_history(w):
                visit(during)
                audit.ProgressAudit.assert_history(c)
                if source == 'hiroba' or mode == 'cross':
                    # An undated standing or a cross-week score interval cannot earn a goal bonus.
                    self.assertEqual(c.scalar("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), 0)
        c.sync()
        visit(after)
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM practice_evidence_gap'), 0)
        rewards = c.sql('SELECT week,SUM(exp),SUM(sand),SUM(bond) FROM reward GROUP BY week ORDER BY week')
        slots = c.sql('SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week')
        before = c.sql('SELECT id,week,exp,sand,bond FROM reward ORDER BY id')
        visit(after)
        self.assertEqual(c.sql('SELECT id,week,exp,sand,bond FROM reward ORDER BY id'), before)
        return dict(practice=counts['practice'], scored=counts['score'], gold=counts['gold_pass'],
                    rewards=rewards, slots=slots)

    def test_repair_keeps_the_actual_number_of_observed_changes(self):
        for source in ('wahlap', 'hiroba'):
            for mode in ('combined', 'single', 'identical', 'split', 'tail', 'cross'):
                with self.subTest(source=source, mode=mode):
                    direct = self.signed(source, mode, '', 'a')
                    events = 1 if mode in ('combined', 'single', 'identical') else 2
                    expected = [(ANCHOR, 15, 15, 0)]
                    if mode == 'cross':
                        expected = [(ANCHOR, 11, 11, 0)]
                        if source == 'wahlap':
                            expected.append((ANCHOR + WEEK, 14, 14, 0))
                    self.assertEqual(direct, dict(practice=events, scored=1, gold=1, rewards=expected,
                                                  slots=[(row[0], 1) for row in expected]))
                    self.assertEqual(self.signed(source, mode, 'a', 'a'), direct)

    def test_repair_does_not_depend_on_platform_order(self):
        for during, after in (('ab', 'ab'), ('ab', 'ba'), ('ba', 'ab'), ('ba', 'ba'), ('a', 'ba'), ('b', 'ab')):
            with self.subTest(during=during, after=after):
                state = self.signed('wahlap', 'tail', during, after, dual=True)
                self.assertEqual(state, dict(practice=2, scored=1, gold=1,
                                             rewards=[(ANCHOR, 15, 15, 0)], slots=[(ANCHOR, 1)]))

    def test_a_restored_history_distinguishes_a_new_chart_from_a_deleted_old_one(self):
        for deleted in (True, False):
            for interrupted in (False, True):
                with self.subTest(deleted=deleted, interrupted=interrupted):
                    c, w = self.opened(rows=3)
                    old = w.rows.pop(0)
                    zero = dict(old, stage_cnt=0, high_score=0, best_score_rank=0, clear_cnt=0, crown='played')
                    if not deleted:
                        w.rows.insert(0, dict(zero))
                    c.sync()
                    c.sync()
                    if interrupted:
                        with interrupted_history(w):
                            c.ask()
                    else:
                        c.ask()
                    if deleted:
                        w.rows.insert(0, dict(zero))
                    w.rows.append(dict(zero, song_no=4))
                    c.sync(1, 4, high_score=850000, best_score_rank=5, clear_cnt=1, crown='silver')
                    c.ask()
                    self.assertEqual(c.sql("SELECT chart,json_extract(spec,'$.category') FROM practice_event "
                                           "WHERE kind='play'"), [('song:4:course:4', 'discovery')])
                    counts = audit.ProgressAudit.assert_history(c)
                    self.assertEqual((counts['practice'], counts['clear'], counts['exploration']), (1, 1, 1))
                    # Once the old counter floor is restored, a new observed increment is legitimate.
                    c.sync(1, stage_cnt=8)
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 1)
                    c.sync(1, high_score=920000)
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 2)
                    self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
                    self.assertEqual(audit.ProgressAudit.assert_history(c)['exploration'], 1)


class AccountVisible(unittest.TestCase):
    """Two adjacent weeks separated by the change of month. Compare what players can read and keep."""
    opened = FinalParity.opened
    # Keep a four-week lead-in even if the candidate release moves to another Monday.
    boundary = next(day for day in count(ANCHOR + 4 * WEEK, WEEK) if datetime.fromtimestamp(day, SHANGHAI).day == 1)
    start = boundary - 4 * WEEK + 600
    first = boundary - DAY + 885
    second = boundary + 885

    def crossing(self, *, source='wahlap', interrupted=False, multi=None, order='回信', score_clock=False):
        c, w = self.opened(source=source, rows=4, now=self.start)
        pool = [practice.action(1)]
        if multi == 'separate':
            pool.extend([crown(2), specialist(3)])
        w.fx.offer(pool)
        w.deliver()
        c.ask()
        if multi == 'same':
            c.sync()
            w.fx.offer([specialist(1)])
            w.deliver()
            c.ask()
        c.sync(seconds=self.boundary - DAY + 600 - w.now)
        c.ask()
        songs = [1, 2, 3] if multi == 'separate' else [1]
        if multi == 'separate':
            w.rows[1].update(full_combo_cnt=1, crown='gold')
        c.sync(*songs, high_score=910000, **(dict(highscore_datetime=iso(self.first)) if score_clock else {}))
        c.sync(*songs, high_score=960000, best_score_rank=5, seconds=DAY,
               **(dict(highscore_datetime=iso(self.second)) if score_clock else {}))
        c.sync()
        if interrupted:
            with interrupted_history(w):
                c.ask()
                for page in ('共同经历', '个人回忆', '回信', '月报'):
                    c.ask('makina ' + page)
        c.sync()
        pages = {'first': c.ask('makina ' + order)}
        rewards = 'SELECT id,week,exp,sand,bond FROM reward ORDER BY id'
        before = c.sql(rewards)
        for page in ('共同经历', '个人回忆', '回信', '月报', '成长对照', '回忆'):
            pages[page] = c.ask('makina ' + page)
        self.assertEqual(c.sql(rewards), before)
        # A request can add a notice to its own page. The facts are already complete in that response.
        self.assertIn('820,000', pages['first'])
        self.assertIn('910,000', pages['first'])
        self.assertIn('820,000', pages['回信'])
        self.assertIn('910,000', pages['回信'])
        self.assertIn('820,000 → 910,000', pages['月报'])
        self.assertIn('960,000', pages['成长对照'])
        for page, delay in (('回信', WEEK), ('月报', 5 * WEEK)):
            w.now = self.boundary + delay + 600
            pages['next' + page] = c.ask('makina ' + page)
        counts = audit.ProgressAudit.assert_history(c)
        self.assertEqual(counts['practice'], 2 * len(songs))
        self.assertEqual(c.count("kind='play'"), 2 * len(songs))
        self.assertEqual(len(c.experiences()), 2 * len(songs))
        return c, pages

    def test_repaired_clock_memory_and_letters_are_consistent_in_each_entry_order(self):
        for gap, order, clock in ((False, '回信', False), (True, '回信', False), (True, '月报', True),
                                  (True, '共同经历', False)):
            with self.subTest(interrupted=gap, first=order, score_clock=clock):
                c, pages = self.crossing(interrupted=gap, order=order, score_clock=clock)
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(25, 25)])
                self.assertIn('910,000 → 960,000', pages['共同经历'])
                self.assertIn('910,000', pages['next回信'])
                self.assertIn('960,000', pages['next回信'])
                self.assertIn('910,000 → 960,000', pages['next月报'])
                self.assertIn('达成目标 1 个 · 金合格 0 个', pages['月报'])
                self.assertIn('达成目标 0 个 · 金合格 1 个', pages['next月报'])
                self.assertIn('第一次一起练习', pages['个人回忆'])
                self.assertEqual([(x.occurred_at, x.pb_before, x.pb_after, x.goal, x.gold)
                                  for x in c.experiences()], [
                    (self.second, 910000, 960000, False, True), (self.first, 820000, 910000, True, False)])
                self.assertEqual(c.sql("SELECT kind,occurred_at FROM growth_memory "
                                       "WHERE kind IN ('practice','score','goal','gold') ORDER BY kind"),
                                 [('goal', self.first), ('gold', self.second),
                                  ('practice', self.first), ('score', self.first)])

    def test_ambiguous_hiroba_upgrade_never_takes_the_month_of_its_receipt(self):
        for gap in (False, True):
            with self.subTest(interrupted=gap):
                c, pages = self.crossing(source='hiroba', interrupted=gap)
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(11, 11)])
                self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
                self.assertIn('达成目标 1 个 · 金合格 0 个', pages['月报'])
                self.assertIn('910,000 → 960,000', pages['共同经历'])
                for name in ('next回信', 'next月报'):
                    self.assertNotIn('960,000', pages[name])
                self.assertIn('分不清它们属于哪一月', pages['next月报'])
                self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"), [(None,)])

    def test_repaired_specialist_and_score_targets_respect_both_per_chart_pricing_and_factual_order(self):
        for multi in ('same', 'separate'):
            for gap in (False, True):
                with self.subTest(multi=multi, interrupted=gap):
                    c, pages = self.crossing(interrupted=gap, multi=multi)
                    same = multi == 'same'
                    # Same chart takes the higher price in each week. The later gold for the
                    # score goal adds only its difference, even if another goal arrived first.
                    value = 29 if same else 67
                    self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(value, value)])
                    self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2 if same else 6)
                    self.assertIn(f'达成目标 {2 if same else 3} 个 · 金合格 1 个', pages['月报'])
                    self.assertIn('达成目标 0 个 · 金合格 1 个', pages['next月报'])
                    self.assertEqual(c.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='gold'"),
                                     [(self.first, f'song:{1 if same else 3}:course:4')])

    def test_an_intervening_score_correction_is_not_part_of_the_next_play_delta(self):
        for gap in (False, True):
            with self.subTest(interrupted=gap):
                c, w = self.opened(now=self.start)
                w.fx.offer([practice.action(1)])
                w.deliver()
                c.ask()
                # The account's best was corrected with no change to its play count.
                w.rows[0]['high_score'] = 880000
                c.sync()
                c.sync(1, high_score=960000)
                c.sync()
                if gap:
                    with interrupted_history(w):
                        c.ask()
                c.sync()
                history = c.ask('makina 共同经历')
                self.assertEqual(c.count("kind='play'"), 1)
                story, = c.experiences()
                self.assertEqual((story.pb_before, story.pb_after, story.pb_delta), (880000, 960000, 80000))
                self.assertIn('880,000 → 960,000', history)
                self.assertNotIn('820,000 → 960,000', history)
                w.now = self.boundary + 600
                self.assertIn('880,000 → 960,000', c.ask('makina 月报'))
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(15, 15)])
                audit.ProgressAudit.assert_history(c)

    def test_a_same_week_interval_can_reveal_an_earlier_pass_and_first_gold(self):
        for training in (True, False):
            for gap in (False, True):
                with self.subTest(training=training, interrupted=gap):
                    c, w = self.opened()
                    w.fx.offer([specialist(1) if training else practice.action(1)])
                    w.deliver()
                    c.ask()
                    c.sync()
                    c.ask()
                    for score in (910000, 960000):
                        clock = {} if training else dict(highscore_datetime=iso(w.now + 285))
                        c.sync(1, high_score=score, **clock)
                    c.sync()
                    if gap:
                        with interrupted_history(w):
                            c.ask()
                    c.sync()
                    c.ask()
                    c.ask('makina 共同经历')
                    self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 1)
                    self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(15, 15)])
                    counts = audit.ProgressAudit.assert_history(c)
                    self.assertEqual((counts['practice'], counts['gold_pass']), (2, 1))
                    self.assertEqual(c.sql("SELECT kind,occurred_at FROM growth_memory WHERE kind IN ('goal','gold') "
                                           "ORDER BY kind"),
                                     [('goal', ANCHOR + 1185), ('gold', ANCHOR + (1185 if training else 1485))])
                    self.assertEqual(sorted((x.play_at, x.pb_before, x.pb_after) for x in c.experiences()),
                                     [(ANCHOR + 1185, 820000, 910000), (ANCHOR + 1485, 910000, 960000)])

    def test_a_corrected_score_and_a_later_stalled_play_do_not_make_a_fictional_breakthrough(self):
        for gap in (False, True):
            with self.subTest(interrupted=gap):
                c, w = self.opened(now=self.start)
                w.fx.offer([practice.action(1)])
                w.deliver()
                c.ask()
                # The correction remains below the target. The next recorded play raises
                # the play count, but it cannot be credited with a pre-existing best.
                w.rows[0]['high_score'] = 880000
                c.sync()
                c.sync(1)
                c.sync()
                earned = set()
                if gap:
                    with interrupted_history(w):
                        c.ask()
                        earned = set(c.sql('SELECT achievement_id,unlocked_at FROM achievement_unlock'))
                c.sync()
                history = c.ask('makina 共同经历')
                self.assertEqual(c.count("kind='play'"), 1)
                self.assertEqual(c.scalar("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'"), 0)
                story, = c.experiences()
                self.assertIsNone(story.pb_delta)
                self.assertNotIn('820,000 → 880,000', history)
                w.now = self.boundary + 600
                self.assertNotIn('820,000 → 880,000', c.ask('makina 月报'))
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(5, 5)])
                self.assertEqual(audit.ProgressAudit.assert_history(c)['score'], 0)
                self.assertTrue(earned <= set(c.sql('SELECT achievement_id,unlocked_at FROM achievement_unlock')))
                self.assertNotIn('第一次记下更高的分数或新徽章', c.ask('makina 回忆'))
                # A later real improvement now supplies the first known score milestone.
                c.sync(1, high_score=960000, highscore_datetime=iso(w.now + 285))
                self.assertIn('880,000 → 960,000', c.ask('makina 共同经历'))
                self.assertEqual(c.sql("SELECT occurred_at,chart FROM growth_memory WHERE kind='score'"),
                                 [(w.now - 15, 'song:1:course:4')])
                self.assertEqual(audit.ProgressAudit.assert_history(c)['score'], 1)
                self.assertTrue(earned <= set(c.sql('SELECT achievement_id,unlocked_at FROM achievement_unlock')))

    def test_recovered_achievement_does_not_leave_uncertainty_in_the_following_month(self):
        for gap in ('none', 'fresh', 'letters_opened'):
            with self.subTest(interrupted=gap):
                c, w = self.opened(source='hiroba', now=self.start)
                w.fx.offer([practice.action(1)])
                w.deliver()
                c.ask()
                c.sync(seconds=self.boundary - DAY + 600 - w.now)
                c.ask()
                c.sync(1, high_score=910000)
                c.sync(seconds=DAY)
                c.sync()
                if gap != 'none':
                    with interrupted_history(w):
                        c.ask()
                        c.ask('makina 月报')
                        if gap == 'letters_opened':
                            w.now = self.boundary + WEEK + 600
                            c.ask('makina 回信')
                            w.now = self.boundary + 5 * WEEK + 600
                            c.ask('makina 月报')
                c.sync()
                self.assertIn('达成目标 1 个 · 金合格 0 个', c.ask('makina 月报 1'))
                if gap == 'letters_opened':
                    c.ask('makina 回信 1')  # The first letter covered the first week of the new month.
                else:
                    w.now = self.boundary + WEEK + 600
                    c.ask('makina 回信')
                    w.now = self.boundary + 5 * WEEK + 600
                following = c.ask('makina 月报')
                self.assertNotIn('分不清它们属于哪一月', following)
                rows = c.sql("SELECT kind,payload FROM makina_review WHERE start_at=? AND kind IN ('week','month') "
                             "ORDER BY kind", self.boundary)
                self.assertEqual([kind for kind, _ in rows], ['month', 'week'])
                for _, payload in rows:
                    self.assertEqual(json.loads(payload)['total'], dict(charts=0, goals=0, golds=0, unsure=0))
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(11, 11)])
                audit.ProgressAudit.assert_history(c)

    def test_a_corrected_target_standing_cannot_spend_the_week_of_a_later_stalled_play(self):
        for visited in (False, True):
            with self.subTest(visited=visited):
                c, w = self.opened()
                w.fx.offer([practice.action(1)])
                w.deliver()
                c.ask()
                w.rows[0]['high_score'] = 930000
                c.sync()  # score above the target was already visible, count still 8
                if visited:
                    c.ask()
                    self.assertEqual(c.count(), 0)
                c.sync(1, seconds=WEEK)
                c.ask()
                self.assertEqual(c.sql("SELECT reward_week FROM practice_event WHERE kind='play'"), [(ANCHOR + WEEK,)])
                self.assertEqual(c.count("kind='growth-pb'"), 0)
                self.assertEqual(c.sql("SELECT week,exp FROM reward WHERE kind='GoalReward'"), [])
                self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand) FROM reward'), [(5, 5)])
                audit.ProgressAudit.assert_history(c)
                # A later verified improvement can be credited without guessing the earlier week.
                c.sync(1, high_score=960000, highscore_datetime=iso(w.now + 285))
                c.ask()
                self.assertEqual(c.count("kind='growth-pb'"), 1)
                self.assertGreater(c.scalar("SELECT COALESCE(SUM(exp),0) FROM reward WHERE kind='GoalReward'"), 0)
                self.assertIn('930,000 → 960,000', c.ask('makina 共同经历'))
                audit.ProgressAudit.assert_history(c)
