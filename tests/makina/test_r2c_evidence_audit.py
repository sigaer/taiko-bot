"""Cross-check independent Publication and delivery evidence using synthetic native accounts."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

import test_r2c_practice as practice
from experience import iso
from test_native import PUBLIC_FILES
from test_r2b_goals import crown as crown_card, specialist
from taiko_bot.makina import chapter_evidence, goal_rewards
from taiko_bot.makina.held_progress import read as held_progress
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.makina.shared_experience_query import _FACTS
from taiko_bot.portfolio import presentation
from taiko_bot.portfolio.batch import BatchStore


FIRST, SECOND = 'song:1:course:4', 'song:2:course:4'


def month_start():
    """Find a Monday on the first of the month even after a launch delay."""
    return next(stamp for stamp in range(ANCHOR + WEEK, ANCHOR + 160 * WEEK, WEEK)
                if datetime.fromtimestamp(stamp, SHANGHAI).day == 1)


class EvidenceAudit(unittest.TestCase):
    def pair(self, *, offer=True, **options):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=3, **options)
        c.ask()
        if offer:
            w.fx.offer([practice.action(1)])
            w.deliver()
            c.ask()
        return c, w

    def test_prior_valid_edge_survives_deletion_or_duplicate_at_the_time_of_read(self):
        # Same evidence, with and without an intervening visit. No reward for
        # the damaged publication, its correction or subsequent page loads.
        for damage in ('delete', 'duplicate', 'conflict', 'reset'):
            for settled in (True, False):
                with self.subTest(damage=damage, settled=settled):
                    c, w = self.pair()
                    c.sync(1, 2, high_score=910010, best_score_rank=5, full_combo_cnt=1, crown='gold')
                    if settled:
                        c.ask()
                    saved = deepcopy(w.rows)
                    if damage == 'delete':
                        w.rows = w.rows[2:]
                    elif damage == 'duplicate':
                        w.rows += deepcopy(w.rows[:2])
                    elif damage == 'conflict':
                        w.rows += [dict(row, stage_cnt=800, high_score=991231) for row in w.rows[:2]]
                    else:
                        for row in w.rows[:2]:
                            row.update(stage_cnt=1, high_score=600000, best_score_rank=2, full_combo_cnt=0,
                                       crown='silver')
                    c.sync()
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 2)
                    self.assertEqual(c.count("kind='growth-pb'"), 2)
                    with w.engine.ledger.snapshot() as conn:
                        facts = [verify(row, conn=conn) for row in conn.execute(
                            _FACTS + "(e.kind<>'goal' OR json_extract(e.spec,'$.category')='score_growth')",
                            (w.fx.player,))]
                    self.assertNotIn(None, facts)
                    self.assertCountEqual([(e.chart, e.kind) for e in facts],
                                          [(chart, kind) for chart in (FIRST, SECOND)
                                           for kind in ('play', 'growth-pb', 'growth-flag', 'growth-crown')]
                                          + [(FIRST, 'goal')])
                    if damage != 'reset':
                        self.assertFalse(c.experiences())
                    w.rows = saved
                    c.sync()
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 2)
                    self.assertCountEqual([(e.chart, e.pb_delta, e.crown) for e in c.experiences()],
                                          [(FIRST, 90010, 'full_combo'), (SECOND, 90010, 'full_combo')])
                    self.assertEqual(c.sql('SELECT chart FROM personal_memory ORDER BY chart'), [(FIRST,), (SECOND,)])
                    c.sync(1, 2, high_score=912000)
                    c.ask()
                    c.ask()
                    self.assertCountEqual([(e.chart, e.pb_delta) for e in c.experiences()],
                                          [(chart, delta) for chart in (FIRST, SECOND) for delta in (90010, 1990)])
                    self.assertEqual(c.count("kind='play'"), 4)
                    self.assertEqual(c.count("kind='growth-pb'"), 4)
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                    self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])

    def test_delivery_inside_the_observation_interval_cannot_erase_real_growth_or_date_a_goal(self):
        # Initial read is ten seconds before the recommendation. A single
        # timed play can date a PB. For a batch of plays the PB may be earlier.
        for cross_week in (False, True):
            start = ANCHOR + (WEEK - 100 if cross_week else 600)
            latest = ANCHOR + (WEEK if cross_week else 0)
            for source, timed in [('wahlap', True), ('wahlap', False), ('hiroba', False)]:
                for total in (9, 10):
                    with self.subTest(cross_week=cross_week, source=source, timed=timed, total=total):
                        c, _ = self.pair(source=source, now=start)
                        options = {} if timed else dict(update_datetime=None)
                        c.sync(1, 2, stage_cnt=total, high_score=910000, best_score_rank=5,
                               full_combo_cnt=1, crown='gold', **options)
                        c.ask()
                        c.ask()
                        play_week = latest if timed or (source == 'hiroba' and not cross_week) else None
                        growth_week = None if total > 9 and cross_week else play_week
                        exact_pb = timed and total == 9
                        for kind in ('play', 'growth-pb', 'growth-flag', 'growth-crown'):
                            week = play_week if kind == 'play' else growth_week
                            exact = timed if kind == 'play' else exact_pb
                            rows = c.sql('SELECT chart,reward_week,occurred_at,target_id FROM practice_event '
                                         'WHERE kind=? ORDER BY chart', kind)
                            self.assertEqual(rows, [(chart, week, start+285 if exact else None, None)
                                                    for chart in (FIRST, SECOND)])
                        stories = c.experiences()
                        self.assertCountEqual([(e.chart, e.pb_delta, e.crown, e.play_week) for e in stories],
                                              [(chart, 90000, 'full_combo', play_week) for chart in (FIRST, SECOND)])
                        self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'),
                                         2 if play_week else 0)
                        self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                         [(6, 6)] if exact_pb else [])
                        self.assertEqual(c.count("kind='goal' AND chart='song:2:course:4'"), 0)

    def test_no_badge_is_not_a_new_grade_or_a_third_bond_direction(self):
        for rank in (0, 1, 2):
            with self.subTest(rank=rank):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=2)
                w.rows[1].update(high_score=0, best_score_rank=0, stage_cnt=0, clear_cnt=0, crown='')
                c.sync()
                c.ask()
                c.sync(1)
                c.sync(2, high_score=410000 if rank < 2 else 550000, best_score_rank=rank)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 2)
                self.assertEqual(c.count("kind='growth-flag'"), int(rank == 2))
                self.assertEqual(c.count("kind='growth-pb'"), 0)
                w.now += 2 * WEEK
                c.ask()
                self.assertEqual(c.scalar('SELECT sum(bond) FROM reward'), 2 if rank == 2 else 1)

    def test_legacy_zero_and_new_unranked_chart_only_yield_a_badge_when_white_is_earned(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=1)
        w.rows[0].update(high_score=320000, best_score_rank=0, clear_cnt=0, crown='')
        c.sync()
        c.ask()
        w.rows.append(dict(w.rows[0], song_no=2, stage_cnt=0))
        c.sync(1, 2, high_score=410000, best_score_rank=1)
        c.ask()
        self.assertEqual(c.count("kind='growth-pb'"), 1)
        self.assertEqual(c.count("kind='growth-flag'"), 0)
        self.assertEqual(c.count("kind='play'"), 2)
        c.sync(1, 2, high_score=550000, best_score_rank=2)
        c.ask()
        self.assertEqual(c.count("kind='growth-flag'"), 2)
        self.assertEqual(c.count("kind='growth-pb'"), 3)

    def test_self_before_issue_and_pass_then_gold_cannot_depend_on_intermediate_visits(self):
        for visit in ('neither', 'before', 'after', 'both'):
            with self.subTest(visit=visit):
                c, w = self.pair(offer=False)
                c.sync(1, 2, high_score=884000)
                if visit in ('before', 'both'):
                    c.ask()
                w.fx.offer([practice.action(1)])
                w.deliver()
                if visit in ('after', 'both'):
                    c.ask()
                c.sync(1, 2, high_score=910000)
                c.sync(1, 2, high_score=955000)
                c.ask()
                c.ask()
                self.assertEqual(c.count("kind='play'"), 6)
                self.assertEqual(c.count("kind='growth-pb'"), 6)
                self.assertEqual(c.count("kind='gold'"), 1)
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                self.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward'"), [(10, 10)])
                self.assertCountEqual([(e.chart, e.pb_delta, e.self_chosen, e.goal, e.gold) for e in c.experiences()],
                                      [(FIRST, 64000, True, False, False),
                                       (FIRST, 26000, False, True, False),
                                       (FIRST, 45000, False, False, True),
                                       *((SECOND, delta, True, False, False) for delta in (64000, 26000, 45000))])

    def test_account_switch_does_not_transfer_a_grant_goal_or_weekly_slot(self):
        c, w = self.pair()
        c.sync(1, 2, high_score=910010)
        c.ask()
        fx = w.fx
        first, second = fx.player, '10002'
        original = fx.state.records
        saved = deepcopy(w.rows)
        fx.state.records = [(2, fx.actor, second, 2, 1, fx.source, 0)]
        fx.player = second
        fx.store = BatchStore(fx.batches, second, makina_root=w.path.parent)
        c.sync()
        c.ask()
        self.assertFalse(c.experiences())
        self.assertEqual(c.scalar('SELECT count(*) FROM practice_event WHERE player=?', second), 0)
        self.assertEqual(c.scalar('SELECT count(*) FROM personal_memory WHERE player=?', second), 0)
        c.sync(1, 2, high_score=911111)
        c.ask()
        self.assertEqual([(e.pb_delta, e.self_chosen) for e in c.experiences()], [(1101, True)] * 2)
        fx.state.records, fx.player, w.rows = original, first, saved
        fx.store = BatchStore(fx.batches, first, makina_root=w.path.parent)
        c.ask()
        self.assertEqual([e.pb_delta for e in c.experiences()], [90010, 90010])
        c.sync(1, 2, high_score=951111)
        c.ask()
        self.assertEqual(c.sql('SELECT player,count(slot) FROM weekly_reward_opportunity GROUP BY player ORDER BY player'),
                         [(first, 2), (second, 2)])
        self.assertEqual(c.sql("SELECT player,sum(exp),sum(sand) FROM reward WHERE kind='GoalReward' GROUP BY player"),
                         [(first, 10, 10)])
        self.assertEqual(c.sql('SELECT player,sum(exp),sum(sand) FROM reward GROUP BY player ORDER BY player'),
                         [(first, 15, 15), (second, 5, 5)])

    def test_source_migration_requires_fresh_observations_and_preserves_old_entitlements(self):
        c, w = self.pair()
        c.sync(1, 2, high_score=910010)
        c.ask()
        fx = w.fx
        for number, source, baseline, fresh in [(2, 'hiroba', 920000, 935000), (3, 'wahlap', 960000, 982000)]:
            fx.state.records = [(number, fx.actor, fx.player, 1, 1, source, 0)]
            fx.source = source
            c.sync(1, 2, high_score=baseline)
            c.ask()
            self.assertFalse(c.experiences())
            self.assertEqual(c.count("kind='play'"), 2 * (number - 1))
            c.sync(1, 2, high_score=fresh)
            c.ask()
            self.assertEqual([(e.pb_delta, e.self_chosen) for e in c.experiences()], [(fresh - baseline, True)] * 2)
            self.assertEqual(c.count("kind='play'"), 2 * number)
            self.assertEqual(c.count("kind='gold'"), 0)
            self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
            self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])

    def test_a_partial_foreign_or_merged_head_cannot_pay_or_poison_adjacent_good_pairs(self):
        for issue in ('partial', 'foreign', 'source', 'merged'):
            with self.subTest(issue=issue):
                c, w = self.pair()
                c.sync(1, 2, high_score=842000)
                w.now += 300
                rows = [dict(row, stage_cnt=500, high_score=999990, update_datetime=iso(w.now - 20))
                        for row in w.rows]
                meta = dict(source='wahlap', source_account=w.fx.player, merge_topology=[], synced_at=iso(w.now - 10))
                meta.update({'partial': dict(full=False), 'foreign': dict(source_account='10002'),
                             'source': dict(source='hiroba'), 'merged': dict(merge_topology=['10002'])}[issue])
                w.fx.publish(dict(songs=rows, _meta=meta))
                if issue == 'partial':
                    c.ask()
                else:
                    with self.assertRaises(NativeReadError) as closed:
                        c.ask()
                    self.assertEqual(closed.exception.code, 'merged' if issue == 'merged' else 'changed')
                self.assertEqual(c.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)
                c.sync()
                c.ask()
                c.sync(1, 2, high_score=931111)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 4)
                self.assertEqual(c.count("kind='gold'"), 0)
                self.assertCountEqual([(e.chart, e.pb_delta) for e in c.experiences()],
                                      [(chart, delta) for chart in (FIRST, SECOND) for delta in (22000, 89111)])
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])

    def test_first_chart_across_monday_distinguishes_absence_from_a_proven_zero(self):
        monday = ANCHOR + WEEK
        for known in (False, True):
            for clock, plays in [(monday-1, 1), (monday, 1), (monday, 2), (None, 1)]:
                with self.subTest(known=known, clock=clock, plays=plays):
                    c = practice.Practice()
                    self.addCleanup(c.doCleanups)
                    w = c.setup_world(rows=2, now=monday - 420)
                    w.rows[1].update(stage_cnt=0, clear_cnt=0, best_score_rank=0, high_score=0, crown='',
                                     update_datetime=None)
                    saved = deepcopy(w.rows)
                    if not known:
                        w.rows.pop()
                    c.sync()
                    c.ask()
                    w.rows = saved
                    c.sync(2, stage_cnt=plays, clear_cnt=1, high_score=831000, best_score_rank=5,
                           crown='silver', update_datetime=iso(clock) if clock else None)
                    c.ask()
                    if not known and clock is None:
                        self.assertEqual(c.count(), 0)
                        continue
                    story, = c.experiences()
                    self.assertEqual(story.first_play, plays == 1)
                    self.assertIsNone(story.pb_delta)
                    self.assertEqual(story.crown, 'clear' if known or plays == 1 else None)
                    week = None if clock is None else (ANCHOR if clock < monday else monday)
                    self.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='play'"),
                                     [(clock, week)])
                    self.assertEqual(c.sql('SELECT week FROM weekly_reward_opportunity'),
                                     [(week,)] if week else [])
                    expected = [(clock, week)] if plays == 1 else [(None, None)] if known else []
                    for kind in ('growth-crown', 'growth-flag'):
                        self.assertEqual(c.sql('SELECT occurred_at,reward_week FROM practice_event WHERE kind=?',
                                               kind), expected)

    def test_first_badge_and_crowns_do_not_claim_a_prior_record_or_an_agreed_target(self):
        c, w = self.pair(offer=False)
        w.rows.append(dict(w.rows[0], song_no=4, stage_cnt=0))
        c.sync(4, high_score=1_000_000, best_score_rank=8, clear_cnt=1, full_combo_cnt=1,
               dondaful_combo_cnt=1, crown='rainbow')
        c.ask()
        self.assertEqual(c.count("kind='growth-pb'"), 0)
        self.assertEqual(c.count("kind='growth-flag'"), 1)
        self.assertEqual(c.scalar('SELECT count(*) FROM practice_target'), 0)
        for number, words in [(1, '第一条记录'), (2, '新徽章'), (4, '全连'), (5, '全良')]:
            page = c.ask(f'makina 回忆详情 {number}')
            self.assertIn(words, page)
            self.assertIn('合成曲 4', page)
            for claim in ('约好', '目标', '皇冠练习', '刷新了自己的成绩'):
                self.assertNotIn(claim, page)
        self.assertIn('一鸣惊人', c.experiences()[0].labels)
        self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='debut'"),
                         [('song:4:course:4', w.now - 15)])
        self.assertIn('一鸣惊人', c.ask('makina 回忆详情 45'))

    def test_first_gold_debut_unlocks_even_if_a_higher_priority_card_leads(self):
        for rank, crown in [(4, 'gold'), (5, 'silver'), (5, 'gold'), (8, 'rainbow')]:
            with self.subTest(rank=rank, crown=crown):
                c, w = self.pair(offer=False)
                c.sync(1)
                c.ask()
                w.rows.append(dict(w.rows[0], song_no=4, stage_cnt=0))
                c.sync(4, high_score={4: 761000, 5: 881000, 8: 1_000_000}[rank], best_score_rank=rank,
                       full_combo_cnt=int(crown == 'gold'), dondaful_combo_cnt=int(crown == 'rainbow'), crown=crown)
                c.ask()
                first_at = w.now - 15
                c.sync(4, high_score=1_000_000, best_score_rank=8, dondaful_combo_cnt=1, crown='rainbow')
                c.ask()
                self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='debut'"),
                                 [('song:4:course:4', first_at)] if rank >= 5 else [])

    def test_four_distinct_weeks_unlock_even_with_a_dedicated_pb_card_every_week(self):
        for scores in ((820000,) * 4, (845000, 865000, 891000, 912000)):
            with self.subTest(scores=scores):
                c, _ = self.pair(offer=False)
                for index, score in enumerate(scores):
                    c.sync(1, high_score=score, seconds=WEEK if index else 300)
                    c.ask()
                    if index < 3:
                        c.sync(1)
                        c.ask()
                    self.assertEqual(c.sql("SELECT chart FROM growth_memory WHERE kind='familiar'"),
                                     [(FIRST,)] if index == 3 else [])
                self.assertIn('4 个自然周', c.ask('makina 回忆详情 46'))

    def test_long_pass_and_six_month_reunion_survive_first_and_merged_cards(self):
        for practiced in (True, False):
            with self.subTest(practiced=practiced):
                c, w = self.pair()
                if practiced:
                    c.sync(1, high_score=840000)
                    c.ask()
                c.sync(1, high_score=1_000_000, best_score_rank=8, seconds=190 * 86400,
                       dondaful_combo_cnt=1, crown='rainbow')
                c.ask()
                c.ask()
                self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='long'"),
                                 [(FIRST, w.now - 15)])
                self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='reunion'"),
                                 [(FIRST, w.now - 15)] if practiced else [])
                for number, words in [(13, '达成推荐目标'), (14, '金合格标准'), (16, '至少 30 天')]:
                    page = c.ask(f'makina 回忆详情 {number}')
                    self.assertIn(words, page)
                    self.assertNotIn('选中它', page)
                    self.assertNotIn('选好的', page)

    def test_four_weeks_on_chart_thirteen_remain_distinct_despite_overflow_and_recent_repeats(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=25)
        c.ask()
        for week in range(4):
            # Rotate other charts so that only #13 has practice across all four weeks.
            c.sync(*(range(1, 13) if week % 2 == 0 else range(14, 26)), seconds=WEEK if week else 300)
            c.ask()
            for _ in range(16):
                c.sync(13)
            c.ask()
            self.assertEqual(c.sql("SELECT chart FROM growth_memory WHERE kind='familiar'"),
                             [('song:13:course:4',)] if week == 3 else [])
        self.assertEqual(c.count("kind='play' AND chart='song:13:course:4'"), 64)
        self.assertEqual(c.sql("SELECT COUNT(*),COUNT(slot),SUM(growth) FROM weekly_reward_opportunity "
                                "WHERE chart='song:13:course:4'"), [(4, 0, 0)])
        self.assertEqual(c.sql('SELECT week,count(slot),sum(growth) FROM weekly_reward_opportunity '
                               'GROUP BY week ORDER BY week'), [(ANCHOR + week * WEEK, 12, 100) for week in range(4)])
        self.assertIn('合成曲 13', c.ask('makina 回忆详情 46'))

    def test_a_collision_with_a_legacy_id_requires_a_clean_pair_on_one_physical_chart(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2)
        for filename in ('song_data.json', 'song_data_raw.json'):
            path = w.fx.songs / filename
            catalog = json.loads(path.read_text())
            catalog[0]['legacy_ids'] = [101]
            path.write_text(json.dumps(catalog))
        c.ask()
        c.sync(1, high_score=840000)
        c.ask()
        self.assertEqual(len(c.experiences()), 1)
        w.rows.append(dict(w.rows[0], song_no=101, high_score=999999))
        c.sync()
        c.ask()
        self.assertFalse(c.experiences())
        w.rows.pop()
        w.rows[0]['song_no'] = 101
        c.sync(1, high_score=950000)
        c.ask()
        self.assertFalse(c.experiences())
        self.assertEqual(c.count("kind='play'"), 1)
        c.sync(1, high_score=960000)
        c.ask()
        self.assertEqual([(e.chart, e.pb_delta) for e in c.experiences()], [(FIRST, 10000)])
        self.assertEqual(c.count("kind='play'"), 2)
        self.assertEqual(c.sql('SELECT chart FROM weekly_reward_opportunity'), [(FIRST,)])

    def test_an_undated_first_badge_never_invents_a_date_or_a_week(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        c.setup_world(rows=1, now=ANCHOR + WEEK - 420)
        w = c.w
        w.rows[0].update(stage_cnt=0, clear_cnt=0, best_score_rank=0, high_score=0, crown='', update_datetime=None)
        c.sync()
        c.ask()
        c.sync(1, clear_cnt=1, high_score=831000, best_score_rank=5, crown='silver', update_datetime=None)
        c.ask()
        self.assertEqual(c.count("kind='play' AND occurred_at IS NULL AND reward_week IS NULL"), 1)
        self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='debut'"), [(FIRST, None)])
        self.assertIn('时间未记录完整', c.ask('makina 回忆详情 45'))
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM weekly_reward_opportunity'), 0)
        for _ in range(3):
            c.sync(1, seconds=WEEK)
            c.ask()
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM growth_memory WHERE kind='familiar'"), 0)
        c.sync(1, seconds=WEEK)
        c.ask()
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM growth_memory WHERE kind='familiar'"), 1)

    def test_fixed_long_page_requires_thirty_days_even_without_an_earlier_attempt(self):
        for offset in (-1, 0):
            with self.subTest(offset=offset):
                c, w = self.pair()
                c.sync(1, high_score=910000, seconds=30 * 86400 + 15 + offset)
                c.ask()
                self.assertEqual(c.sql("SELECT chart,occurred_at FROM growth_memory WHERE kind='long'"),
                                 [(FIRST, w.now - 15)] if offset == 0 else [])
                self.assertEqual(c.scalar("SELECT COUNT(*) FROM personal_memory WHERE kind='long'"), 0)


class PersonalBestEvidence(unittest.TestCase):
    """A high-score clock is an independent consistency check, never an attendance clock."""

    def prepare(self, now=ANCHOR + 600, *, old_clock=False, card=None, delivery_delay=0):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2, now=now)
        if old_clock:
            for row in w.rows:
                row.update(highscore_datetime=iso(now - 3600))
            c.sync()
        c.ask()
        w.now += delivery_delay
        w.fx.offer([card or practice.action(1)])
        w.deliver()
        c.ask()
        return c, w

    def test_absent_empty_and_equivalent_seconds_do_not_erase_a_valid_change(self):
        played = ANCHOR + 885
        naive = datetime.fromtimestamp(played, SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
        utc = datetime.fromtimestamp(played, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        for fields in [{}, *(dict(highscore_datetime=t) for t in (None, '', naive, iso(played), utc))]:
            with self.subTest(fields=fields):
                c, _ = self.prepare()
                c.sync(1, 2, high_score=930000, best_score_rank=6, **fields)
                c.ask()
                self.assertEqual(c.count("kind='play' AND grade='A'"), 2)
                self.assertEqual(c.count("kind IN ('growth-pb','growth-flag') AND grade='A'"), 4)
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])
                self.assertEqual([e.pb_delta for e in c.experiences()], [110000, 110000])

    def test_invalid_stale_or_later_than_last_play_cannot_certify_a_pb_or_badge(self):
        now = ANCHOR + 600
        for bad in ('not-a-time', iso(now)[:10], iso(now - 86400), iso(now + 286), iso(now + 86400)):
            with self.subTest(value=bad):
                c, _ = self.prepare()
                c.sync(1, 2, high_score=930000, best_score_rank=6, full_combo_cnt=1, crown='gold',
                       highscore_datetime=bad)
                c.ask()
                c.ask()
                self.assertEqual(c.count("kind='play' AND grade='A'"), 2)
                self.assertEqual(c.count("kind='growth-crown' AND grade='A'"), 2)
                self.assertEqual(c.count("kind IN ('growth-pb','growth-flag','gold')"), 0)
                self.assertEqual(c.count("kind='goal' AND json_extract(spec,'$.category')='score_growth'"), 0)
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                self.assertEqual(c.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)
                self.assertEqual([(e.crown, e.pb_delta) for e in c.experiences()], [('full_combo', None)] * 2)

    def test_pb_time_alone_never_assigns_an_undated_play_to_a_week(self):
        c, w = self.prepare()
        c.sync(1, 2, high_score=930000, best_score_rank=6, highscore_datetime=iso(w.now + 285),
               update_datetime=None)
        c.ask()
        self.assertEqual(c.count("kind='play' AND occurred_at IS NULL AND reward_week IS NULL"), 2)
        self.assertEqual(c.count("kind IN ('growth-pb','growth-flag') AND occurred_at IS NULL AND reward_week IS NULL"), 4)
        self.assertEqual(c.scalar('SELECT count(*) FROM weekly_reward_opportunity'), 0)
        self.assertEqual(c.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)

    def test_an_old_unchanged_pb_cannot_block_a_new_play_or_crown(self):
        c, _ = self.prepare(old_clock=True)
        c.sync(1, 2, full_combo_cnt=1, crown='gold')
        c.ask()
        self.assertEqual(c.count("kind='growth-pb'"), 0)
        self.assertEqual(c.count("kind='growth-crown'"), 2)
        self.assertEqual(c.count("kind='play'"), 2)
        self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)

    def test_first_pb_before_the_receipt_or_an_inconsistent_gold_never_pays_that_target(self):
        c, w = self.prepare(delivery_delay=60)
        c.sync(1, high_score=930000, best_score_rank=6, highscore_datetime=iso(w.now - 1))
        c.ask()
        self.assertEqual(c.count("kind='growth-pb'"), 1)
        self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
        self.assertEqual(c.scalar("SELECT count(*) FROM reward WHERE kind='GoalReward'"), 0)
        c, w = self.prepare()
        c.sync(1, high_score=930000, best_score_rank=6, highscore_datetime=iso(w.now + 285))
        c.ask()
        c.sync(1, high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now - 100))
        c.ask()
        self.assertEqual(c.count("kind='play'"), 2)
        self.assertEqual(c.count("kind='growth-pb'"), 1)
        self.assertEqual(c.count("kind='gold'"), 0)
        self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])

    def test_valid_pb_before_a_later_play_in_the_same_batch_dates_neither_milestone_to_that_play(self):
        for cross in (False, True):
            with self.subTest(cross=cross):
                c, w = self.prepare(ANCHOR + WEEK - 400 if cross else ANCHOR + 600)
                c.sync()
                c.sync(1, 2, high_score=930000, best_score_rank=6, stage_cnt=10,
                       highscore_datetime=iso(w.now + 85))
                c.ask()
                self.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='play'"),
                                 [(w.now - 15, ANCHOR + WEEK if cross else ANCHOR)] * 2)
                self.assertEqual(c.sql("SELECT grade,occurred_at,reward_week FROM practice_event "
                                       "WHERE kind IN ('growth-pb','growth-flag')"), [('B', None, None if cross else ANCHOR)] * 4)
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [] if cross else [(6, 6)])

    def test_even_a_two_second_disagreement_can_put_the_score_and_last_play_in_different_weeks(self):
        for cross in (False, True):
            with self.subTest(cross=cross):
                c, w = self.prepare(ANCHOR + WEEK - 600 if cross else ANCHOR + 600)
                c.sync()
                best = w.now + 299
                c.sync(1, 2, seconds=316, high_score=930000, best_score_rank=6, full_combo_cnt=1,
                       crown='gold', highscore_datetime=iso(best))
                c.ask()
                week = ANCHOR + WEEK if cross else ANCHOR
                self.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event "
                                       "WHERE kind IN ('play','growth-crown')"), [(best + 2, week)] * 4)
                self.assertEqual(c.sql("SELECT grade,occurred_at,interval_start,interval_end,reward_week "
                                       "FROM practice_event WHERE kind IN ('growth-pb','growth-flag') OR "
                                       "(kind='goal' AND json_extract(spec,'$.category')='score_growth')"),
                                 [('B', None, best, best + 2, None if cross else week)] * 5)
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [] if cross else [(6, 6)])

    def test_a_score_conflict_does_not_cancel_a_real_crown_goal_or_prove_its_gold_badge(self):
        card = dict(practice.action(1), module='crown', kind='full_combo', goal='全连', target=None,
                    lifecycle=dict(field='full_combo_cnt', threshold=1))
        for crown in ('gold', 'dondaful'):
            with self.subTest(crown=crown):
                c, w = self.prepare(card=card)
                perfect = crown == 'dondaful'
                c.sync(1, high_score=1_000_000 if perfect else 960000, best_score_rank=8 if perfect else 7,
                       highscore_datetime=iso(w.now + WEEK), crown=crown,
                       full_combo_cnt=int(not perfect), dondaful_combo_cnt=int(perfect))
                c.ask()
                self.assertEqual(c.count("kind IN ('growth-flag','growth-pb')"), 0)
                story, = c.experiences()
                self.assertTrue(story.goal)
                self.assertEqual(story.gold, perfect)  # a verified perfect crown independently satisfies gold
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [(20, 20)] if perfect else [(12, 12)])

    def test_the_live_lease_checks_the_pb_clock_but_does_not_require_it_in_an_older_receipt(self):
        c, w = self.prepare()
        c.sync(1, high_score=930000, best_score_rank=6, highscore_datetime=iso(w.now + 285))
        c.ask()
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            row = dict(conn.execute(_FACTS + "e.kind='growth-pb'", (w.fx.player,)).fetchone())
            detail = json.loads(row['detail'])
            self.assertIsNotNone(verify(row, grant=grant, conn=conn, now=w.now))
            detail['current_observation']['bestAt'] = iso(w.now - 16)
            self.assertIsNone(verify(dict(row, detail=json.dumps(detail)), grant=grant, conn=conn, now=w.now))
            del detail['current_observation']['bestAt']
            self.assertIsNotNone(verify(dict(row, detail=json.dumps(detail)), grant=grant, conn=conn, now=w.now))

    def test_a_disputed_score_on_an_fc_cannot_block_a_later_independent_upgrade(self):
        for conflict in (-WEEK, WEEK):
            for later in ('unchanged', 'another conflict', 'new best', 'perfect'):
                with self.subTest(conflict=conflict, later=later):
                    c, w = self.prepare(card=crown_card(1))
                    c.sync(1, high_score=960000, best_score_rank=7, full_combo_cnt=1, crown='gold',
                           highscore_datetime=iso(w.now + conflict))
                    c.ask()
                    self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(12, 12)])
                    self.assertFalse(any(e.gold for e in c.experiences()))
                    change = {}
                    if later in ('another conflict', 'new best'):
                        change = dict(high_score=965000,
                                      highscore_datetime=iso(w.now + (285 if later == 'new best' else -WEEK)))
                    elif later == 'perfect':
                        change = dict(high_score=1000000, best_score_rank=8, dondaful_combo_cnt=1,
                                      crown='dondaful', highscore_datetime=iso(w.now + 285))
                    c.sync(1, **change)
                    c.ask()
                    c.ask()
                    confirmed = later in ('new best', 'perfect')
                    self.assertEqual(c.count("kind='gold'"), int(confirmed))
                    self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"),
                                     [(12, 12), (8, 8)] if confirmed else [(12, 12)])
                    self.assertEqual(sum(item.gold for item in c.experiences()), int(confirmed))
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
                    c.sync(1)
                    c.ask()
                    self.assertEqual(c.count("kind='gold'"), int(confirmed))
                    self.assertEqual(c.scalar("SELECT sum(exp) FROM reward WHERE kind='GoalReward'"),
                                     20 if confirmed else 12)

    def test_a_later_clean_observation_cannot_be_bypassed_by_the_original_baseline(self):
        for card, amount in ((practice.action(1), 0), (crown_card(1), 12), (specialist(1), 6)):
            for checkpoint in ('none', 'passive', 'visited'):
                with self.subTest(module=card['module'], checkpoint=checkpoint):
                    c, w = self.prepare(card=dict(card, status='当前分数', currentScore=820000))
                    if checkpoint != 'none':
                        c.sync()
                    if checkpoint == 'visited':
                        c.ask()
                    # The clock predates the previous trusted sync. With a checkpoint it also
                    # postdates the original delivery, so the original endpoints alone look plausible.
                    c.sync(1, high_score=960000, best_score_rank=7, full_combo_cnt=1, crown='gold',
                           highscore_datetime=iso(w.now - 30))
                    c.ask()
                    self.assertEqual(c.count("kind='growth-pb'"), 0)
                    self.assertEqual(c.count("kind='growth-crown'"), 1)
                    self.assertEqual(c.count("kind='play'"), 1)
                    self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                     [(amount, amount)] if amount else [])
                    current = c.ask('makina 任务')
                    self.assertNotIn('已达成 · 金合格', current)
                    with w.fx.reader.grant(w.fx.actor) as grant:
                        sheet = grant._batch.held_sheet()
                        ids = [action['actionId'] for action in sheet['displayActions']]
                        facts = held_progress(grant, w.path, sheet['batchId'], ids, w.now)
                        held = presentation.project_held(sheet, facts)
                        song, = (song for section in held.sections for song in section.cards)
                        self.assertEqual((song.done, song.golden), (bool(amount), False))
                        if card['module'] == 'pb' and checkpoint != 'none':
                            # Since 0.54.5 an unverified score has no status label.
                            self.assertTrue(song.reference)
                            self.assertIsNone(song.progress)
                        else:
                            self.assertNotIn('已达成 · 金合格', song.progress)
                    self.assertIn('金色三重奏 0/3', c.ask('makina 适用目标'))
                    self.assertNotIn('金合格', c.ask('makina 共同经历'))
                    self.assertEqual(c.scalar("SELECT count(*) FROM growth_memory WHERE kind='gold'"), 0)
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
                    c.sync()
                    c.ask()
                    c.sync(1)
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), 2)
                    self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"),
                                     [(amount, amount)] if amount else [])
                    self.assertNotIn('已达成 · 金合格', c.ask('makina 任务'))

    def test_undisputed_first_play_does_not_date_its_badge_with_the_last_play_clock(self):
        c, w = self.prepare(now=ANCHOR + WEEK - 300)
        w.rows.append(dict(w.rows[0], song_no=3, stage_cnt=0))
        c.sync(3, seconds=316, high_score=830000, best_score_rank=5, highscore_datetime=iso(ANCHOR + WEEK - 1))
        c.ask()
        story, = c.experiences()
        self.assertTrue(story.first_play)
        self.assertIn('一鸣惊人', story.labels)
        self.assertEqual(story.play_week, ANCHOR + WEEK)
        self.assertEqual(c.sql("SELECT occurred_at,reward_week FROM practice_event WHERE kind='growth-flag'"),
                         [(None, None)])
        self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='debut'"), [(None,)])
        self.assertIsNone(story.occurred_at)
        edge = ANCHOR + WEEK
        w.now += WEEK
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
            this_week = chapter_evidence.summarize(db, grant, edge, edge + WEEK, w.now)
            both = chapter_evidence.summarize(db, grant, edge - WEEK, edge + WEEK, w.now)
            self.assertTrue(this_week['moments'][0]['first_play'])
            self.assertNotIn('一鸣惊人', this_week['moments'][0]['labels'])
            self.assertIn('一鸣惊人', both['moments'][0]['labels'])

    def test_hiroba_capture_times_do_not_supply_wahlap_grade_or_play_clocks(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=1, source='hiroba')
        c.ask()
        c.sync(1, high_score=860000, best_score_rank=5, highscore_datetime=iso(w.now + 280))
        c.ask()
        self.assertEqual(c.count("kind IN ('play','growth-pb','growth-flag') AND grade='B' "
                                 "AND occurred_at IS NULL AND reward_week IS NOT NULL"), 3)
        self.assertEqual(c.count("json_type(detail,'$.current_observation.bestAt') IS NOT NULL"), 0)

    def test_no_prior_record_and_a_real_zero_are_distinct_when_the_only_play_has_a_stale_pb(self):
        for clock in ('old', 'future'):
            for explicit_zero in (True, False):
                with self.subTest(clock=clock, explicit_zero=explicit_zero):
                    c = practice.Practice()
                    self.addCleanup(c.doCleanups)
                    w = c.setup_world(rows=1)
                    empty = dict(w.rows[0], song_no=2, stage_cnt=0, clear_cnt=0, best_score_rank=0, high_score=0,
                                 crown='', update_datetime=None)
                    if explicit_zero:
                        w.rows.append(empty)
                        c.sync()
                    c.ask()
                    if not explicit_zero:
                        w.rows.append(empty)
                    old = iso(w.now + (-86400 if clock == 'old' else 86400))
                    c.sync(2, clear_cnt=1, high_score=830000, best_score_rank=5, crown='silver',
                           highscore_datetime=old)
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), int(explicit_zero))
                    self.assertEqual(c.count("kind='growth-crown'"), int(explicit_zero))
                    self.assertEqual(c.count("kind IN ('growth-pb','growth-flag')"), 0)
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), int(explicit_zero))
                    self.assertEqual(c.scalar("SELECT count(*) FROM growth_memory WHERE kind='debut'"), 0)
                    c.sync(2, high_score=850000, highscore_datetime=iso(w.now + 285))
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), int(explicit_zero) + 1)
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
                    self.assertEqual(c.count("kind='growth-pb'"), 1)

    def test_self_chosen_score_clock_cannot_precede_activation_or_the_first_visit(self):
        for enrolled, delta, accepted in [(-300, -30, False), (-300, 0, True), (600, 599, False), (600, 601, True)]:
            with self.subTest(enrolled=enrolled, pb=delta):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=1, now=ANCHOR + enrolled)
                c.ask()
                c.sync(1, seconds=316, high_score=930000, best_score_rank=6, full_combo_cnt=1,
                       crown='gold', highscore_datetime=iso(ANCHOR + delta))
                c.ask()
                self.assertEqual(c.count("kind='play'"), 1)
                self.assertEqual(c.count("kind='growth-crown'"), 1)
                self.assertEqual(c.count("kind='growth-pb'"), int(accepted))
                self.assertEqual(c.count("kind='growth-flag'"), int(accepted))
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)
                self.assertEqual(c.scalar("SELECT count(*) FROM growth_memory WHERE kind='score'"), int(accepted))

    def test_first_badge_before_activation_or_enrolment_does_not_unlock_the_debut(self):
        for boundary in (ANCHOR, ANCHOR + WEEK):
            for known_zero in (False, True):
                with self.subTest(boundary=boundary, known_zero=known_zero):
                    c = practice.Practice()
                    self.addCleanup(c.doCleanups)
                    w = c.setup_world(rows=1, now=boundary - 600)
                    candidate = dict(w.rows[0], song_no=2, stage_cnt=0, clear_cnt=0, best_score_rank=0,
                                     high_score=0, crown='', update_datetime=None)
                    if known_zero:
                        w.rows.append(candidate)
                    c.sync()
                    if boundary > ANCHOR:
                        w.now = boundary
                    c.ask()
                    if not known_zero:
                        w.rows.append(candidate)
                    c.sync(2, seconds=boundary + 16 - w.now, high_score=830000, best_score_rank=5,
                           clear_cnt=1, crown='silver', highscore_datetime=iso(boundary - 1))
                    c.ask()
                    self.assertEqual(c.count("kind='play'"), int(known_zero))
                    self.assertEqual(c.count("kind='growth-crown'"), int(known_zero))
                    self.assertEqual(c.count("kind='growth-flag'"), 0)
                    self.assertEqual(c.scalar("SELECT count(*) FROM growth_memory WHERE kind='debut'"), 0)
                    self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), int(known_zero))
                    self.assertNotIn('一鸣惊人', c.ask('makina 共同经历'))

    def test_two_plays_across_activation_can_preserve_a_proven_new_best_but_never_date_it(self):
        for when in (-1, 1, None):
            with self.subTest(best=when):
                c, w = self.prepare(now=ANCHOR - 600)
                clock = {} if when is None else dict(highscore_datetime=iso(ANCHOR + when))
                c.sync(1, 2, seconds=660, stage_cnt=10, high_score=950000, best_score_rank=6, **clock)
                c.ask()
                self.assertEqual(c.count("kind='play'"), 2)
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                self.assertFalse(c.sql("SELECT id FROM reward WHERE kind='GoalReward'"))
                rows = c.sql("SELECT chart,grade,occurred_at,reward_week FROM practice_event WHERE kind='growth-pb'")
                if when == 1:
                    self.assertCountEqual(rows, [(chart, 'B', None, None) for chart in (FIRST, SECOND)])
                    self.assertCountEqual([(story.chart, story.pb_delta) for story in c.experiences()],
                                          [(chart, 130000) for chart in (FIRST, SECOND)])
                else:
                    self.assertFalse(any(chart == SECOND for chart, *_ in rows))

    def test_already_issued_pre_activation_goal_remains_valid_under_its_original_rules(self):
        c, w = self.prepare(now=ANCHOR - 3600)
        c.sync(1, 2, high_score=930000, best_score_rank=6, highscore_datetime=iso(w.now + 285))
        c.ask()
        self.assertEqual(c.sql("SELECT chart,reward_week FROM practice_event WHERE kind='play'"), [(FIRST, ANCHOR - WEEK)])
        self.assertEqual(c.count("kind='growth-pb'"), 1)
        self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])
        w.now = ANCHOR + 100
        c.ask()
        self.assertEqual(c.count("kind='play'"), 1)
        self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])

    def test_specialist_pass_and_gold_on_the_first_attempt_have_independent_proof(self):
        monday = ANCHOR + WEEK
        for cause, best, total, golden, amount in [
                ('pre-issue', monday - 541, 9, False, 6),
                ('split clocks', monday - 1, 9, True, 6),
                ('multiple', monday - 1, 10, True, 6),
                ('exact', monday + 1, 9, True, 10)]:
            with self.subTest(cause=cause):
                c, w = self.prepare(now=monday - 600, card=specialist(1), delivery_delay=60)
                c.sync(1, seconds=556, high_score=930000, best_score_rank=6, stage_cnt=total,
                       highscore_datetime=iso(best))
                c.ask()
                c.ask()
                self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"),
                                 [(monday, amount, amount)])
                self.assertEqual(c.sql('SELECT week,slot FROM weekly_reward_opportunity'), [(monday, 1)])
                self.assertEqual(c.scalar("SELECT count(*) FROM growth_memory WHERE kind='gold'"), int(golden))
                self.assertEqual(any(item.gold for item in c.experiences()), golden)
                if golden and amount == 6:
                    self.assertIsNone(c.scalar("SELECT occurred_at FROM growth_memory WHERE kind='gold'"))
                with w.engine.ledger.snapshot() as conn:
                    considered = goal_rewards.progress(conn, w.fx.player, monday)
                    self.assertEqual(considered['gold'], {FIRST} if amount == 10 else set())
                if cause == 'pre-issue':
                    c.sync(1, high_score=935000, highscore_datetime=iso(w.now + 285))
                    c.ask()
                    self.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward' ORDER BY id"), [(6,), (4,)])

    def test_without_a_pb_clock_multiple_attempts_need_a_post_issue_baseline(self):
        monday = ANCHOR + WEEK
        for checkpoint in (False, True):
            with self.subTest(checkpoint=checkpoint):
                c, w = self.prepare(now=monday - 600, card=specialist(1), delivery_delay=60)
                if checkpoint:
                    c.sync()
                    c.ask()
                c.sync(1, seconds=monday + 16 - w.now, stage_cnt=10, high_score=930000, best_score_rank=6)
                c.ask()
                self.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"), [(monday, 6, 6)])
                self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"),
                                 [(None,)] if checkpoint else [])
                self.assertEqual(any(item.gold for item in c.experiences()), checkpoint)
                self.assertEqual(c.count("kind='growth-pb' AND reward_week IS NULL"), 1)
                w.now += WEEK
                letter = c.ask('makina 回信')
                self.assertIn('达成了 1 个目标', letter)
                self.assertNotIn('金合格', letter)
                self.assertNotIn('930,000', letter)
                with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
                    week = chapter_evidence.summarize(db, grant, monday, monday + WEEK, w.now)
                    self.assertEqual((week['goals'], week['golds'], week['bests']), (1, 0, 0))
                    self.assertFalse(any(item['long_days'] or item['gold'] for item in week['moments']))

    def test_only_the_crown_and_pass_belong_to_the_new_week_and_month(self):
        edge = month_start()
        for card in (specialist(1), crown_card(1)):
            with self.subTest(goal=card['module']):
                c, w = self.prepare(now=edge - 600, card=card)
                c.sync()
                c.sync(1, seconds=316, high_score=960000, best_score_rank=7, full_combo_cnt=1,
                       crown='gold', highscore_datetime=iso(edge - 1))
                c.ask()
                w.now += WEEK
                letter = c.ask('makina 回信')
                self.assertIn('全连', letter)
                self.assertIn('达成了 1 个目标', letter)
                self.assertNotIn('金合格', letter)
                self.assertNotIn('960,000', letter)
                with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
                    week = chapter_evidence.summarize(db, grant, edge, edge + WEEK, w.now)
                    wider = chapter_evidence.summarize(db, grant, edge - WEEK, edge + WEEK, w.now)
                    self.assertEqual((week['goals'], week['golds'], week['bests']), (1, 0, 0))
                    self.assertEqual((wider['goals'], wider['golds'], wider['bests']), (1, 1, 1))
                    self.assertEqual([(row['crown'], row['gold'], row['pb_delta']) for row in week['moments']],
                                     [('full_combo', False, None)])
                w.now = edge + 35 * 86400
                month = c.ask('makina 月报')
                self.assertIn('全连 1 张', month)
                self.assertIn('金合格 0 个', month)
                self.assertNotIn('960,000', month)
                self.assertNotIn('目标金合格', month)
                for kind in ('week', 'month'):
                    stored = json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind=? AND start_at=?",
                                                 kind, edge))
                    self.assertEqual(stored['counts'], dict(charts=1, goals=1, golds=0, unsure=0))
                    self.assertEqual([(m['crown'], m['gold'], m['pb']) for m in stored['moments']],
                                     [('full_combo', False, None)])
                    self.assertFalse(stored.get('changes'))
                amount = {'specialist': 6, 'crown': 12}[card['module']]
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(amount, amount)])

    def test_a_crown_does_not_assign_its_timestamp_to_the_merged_best_or_gold(self):
        edge = ANCHOR + WEEK
        c, w = self.prepare(now=edge - 600, card=specialist(1))
        c.sync()
        c.sync(1, seconds=316, high_score=960000, best_score_rank=7, full_combo_cnt=1,
               crown='gold', highscore_datetime=iso(edge - 1))
        c.ask()
        story, = c.experiences()
        self.assertEqual((story.gold, story.crown, story.pb_delta), (True, 'full_combo', 140000))
        self.assertEqual(story.play_at, edge + 1)
        self.assertIsNone(story.occurred_at)
        self.assertLess(story.interval_start, edge)
        self.assertGreater(story.interval_end, edge)
        for command in ('共同经历', '回忆卡 1', '分享 回忆 1'):
            text = c.ask('makina ' + command)
            self.assertIn('这段时间', text)
            for stamp in (edge - 1, edge + 1):
                self.assertIn(datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y.%m.%d'), text)
            self.assertIn('960,000', text)
            self.assertIn('金合格', text)

    def test_an_ordinary_pass_without_gold_still_offers_the_original_goal_from_the_letter(self):
        edge = ANCHOR + WEEK
        for card in (specialist(1), crown_card(1)):
            with self.subTest(goal=card['module']):
                c, w = self.prepare(now=edge - 600, card=card)
                c.sync()
                c.sync(1, seconds=316, full_combo_cnt=1, crown='gold', highscore_datetime=iso(edge - 1500))
                c.ask()
                w.now += WEEK
                self.assertIn('加入第 1 首', c.ask('makina 回信'))
                row = json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='week' AND start_at=?", edge))
                goal, = row['next']
                self.assertEqual(goal['chart'], FIRST)
                self.assertEqual(goal['line'], '金合格线')
                self.assertIn('加好了，已放进练习清单', c.ask(f"makina 加入清单 目标 {goal['target']}"))
                self.assertIn('已在清单里', c.ask('makina 回信'))
                amount = {'specialist': 6, 'crown': 12}[card['module']]
                self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(amount, amount)])

    def test_a_later_gold_with_uncertain_week_never_pays_an_extra_four(self):
        monday = ANCHOR + WEEK
        for card in (practice.action(1), specialist(1)):
            with self.subTest(module=card['module']):
                c, w = self.prepare(now=monday - 600, card=card)
                if card['module'] == 'pb':
                    c.sync(1, high_score=910000, best_score_rank=6, highscore_datetime=iso(w.now + 285))
                else:
                    c.sync(1)
                c.ask()
                c.sync(1, seconds=316, high_score=960000, best_score_rank=7, highscore_datetime=iso(monday - 1))
                c.ask()
                self.assertEqual(c.sql("SELECT week,exp FROM reward WHERE kind='GoalReward'"), [(ANCHOR, 6)])
                self.assertEqual(c.sql("SELECT grade,occurred_at,reward_week FROM practice_event WHERE kind='gold'"),
                                 [('B', None, None)])
                self.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='gold'"), [(None,)])
                self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 2)
                self.assertTrue(any(e.gold and e.reward_week is None for e in c.experiences()))

    def test_two_dated_golds_and_a_cross_week_specialist_do_not_make_a_trio(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        monday = ANCHOR + WEEK
        w = c.setup_world(rows=3, now=monday - 600)
        c.ask()
        w.fx.offer([practice.action(1), practice.action(2), specialist(3)])
        w.deliver()
        c.ask()
        w.rows[2]['highscore_datetime'] = iso(monday - 1)
        c.sync(1, 2, 3, seconds=616, high_score=960000, best_score_rank=7)
        c.ask()
        self.assertEqual(c.scalar("SELECT sum(exp) FROM reward WHERE kind='GoalReward'"), 26)
        self.assertFalse(c.sql("SELECT id FROM reward WHERE entitlement='continuous/weekly/three_golds'"))
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(goal_rewards.progress(conn, w.fx.player, monday)['gold'], {FIRST, SECOND})


class ReviewCounts(unittest.TestCase):
    def room(self, count):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        edge = month_start()
        w = c.setup_world(rows=count, now=edge + 600)
        if count > 30:
            songs = [dict(id=i, song_name=f'合成曲 {i}', shelf_status=0, level_4=6) for i in range(1, count + 1)]
            for filename in PUBLIC_FILES[:2]:
                (w.fx.songs / filename).write_text(json.dumps(songs), encoding='utf-8')
        c.ask()
        return c, w, edge

    def test_more_than_eight_pages_do_not_cap_the_crown_total_or_drop_a_kept_memory(self):
        c, w, edge = self.room(386)
        c.sync(1, high_score=921000, best_score_rank=6, full_combo_cnt=1, crown='gold')
        c.ask()
        self.assertIn('放进收藏', c.ask('makina 收藏回忆 1'))
        c.sync(*range(2, 387), high_score=929000, best_score_rank=6, full_combo_cnt=1, crown='gold')
        c.ask()
        self.assertEqual(c.count("kind='growth-crown'"), 386)
        w.now += 35 * 86400
        text = c.ask('makina 月报')
        self.assertIn('不同谱面 386 张', text)
        self.assertIn('全连 386 张', text)
        row = json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='month' AND start_at=?", edge))
        self.assertEqual(row['crowns'], {'full_combo': 386})
        self.assertEqual((row['moments'][0]['chart'], row['moments'][0]['number']), (FIRST, 1))
        self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 12)

    def test_beating_an_fc_target_with_a_perfect_crown_never_counts_an_extra_fc_card(self):
        c, w, edge = self.room(2)
        w.fx.offer([crown_card(1)])
        w.deliver()
        c.ask()
        c.sync(1, 2, dondaful_combo_cnt=1, full_combo_cnt=1, high_score=960000,
               best_score_rank=7, crown='dondaful')
        c.ask()
        self.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(20, 20)])
        self.assertEqual([story.crown for story in c.experiences()], ['dondaful_combo'] * 2)
        w.now += 35 * 86400
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            summary = chapter_evidence.summarize(conn, grant, edge, edge + WEEK, w.now)
            self.assertEqual(summary['crowns'], [['dondaful_combo', 2]])
        text = c.ask('makina 月报')
        self.assertIn('全良 2 张', text)
        self.assertNotIn('全连 1 张', text)
        self.assertEqual(c.count("kind='growth-crown'"), 2)
