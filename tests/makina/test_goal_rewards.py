"""Level rewards, the gold line, weekly extras and the weeks they may touch."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from taiko_bot import goal_levels
from taiko_bot.makina import goal_rewards
from taiko_bot.makina.engine import week_start
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import settle_for_sheet
from taiko_bot.practice_status import GOLDEN, REACHED, label

WEEK = 7 * 86400


def card(kind='stable_pb', module='pb', target=900000, stage=None, readiness='ready_now'):
    return dict(kind=kind, module=module, target=target, trainingStage=stage, readiness=readiness)


class GoalLevelTests(unittest.TestCase):
    def test_levels_follow_the_goal_not_its_readiness_alone(self):
        for expected, cards in {
            'daily': (card('light_pb'), card('train_burst', 'specialist', None, '巩固', None)),
            'growth': (card(), card('balanced_pb'), card('flag_jinya', 'flag', 802200), card('clear', 'crown', None),
                       card('train_burst', 'specialist', None, '进阶', None)),
            'stretch': (card('challenge_pb'), card('full_combo', 'crown', None), card('dondaful_combo', 'crown', None),
                        card('flag_goku', 'flag', 1000000), card('flag_fenya', 'flag', 903000, None, 'reasonable_stretch'),
                        card('train_burst', 'specialist', None, '挑战', None))}.items():
            self.assertEqual({goal_levels.level(c) for c in cards}, {expected})

    def test_gold_line_leaves_room_below_the_ceiling(self):
        self.assertEqual([goal_levels.gold_score(card(target=t)) for t in (800000, 900000, 802200, 985000, 1000000)],
                         [880000, 940000, 881400, 991000, 1000000])
        for target in range(700000, 1000000, 1100):
            line = goal_levels.gold_score(card(target=target))
            self.assertTrue(target < line <= 1000000 and line % 100 == 0, target)
        self.assertIsNone(goal_levels.gold_score(card('full_combo', 'crown', None)))

    def test_harder_levels_and_gold_always_pay_more(self):
        for _, table in goal_rewards.TABLES:
            levels = [table['levels'][name] for name in goal_levels.LEVELS]
            self.assertTrue(all(row['gold'] > row['pass'] > 0 for row in levels))
            for grade in ('pass', 'gold'):
                values = [row[grade] for row in levels]
                self.assertEqual(values, sorted(set(values)))

    def test_no_table_before_its_first_monday(self):
        first = goal_rewards.TABLES[0][0]
        self.assertEqual(first, week_start(first))
        self.assertIsNone(goal_rewards.table(first - WEEK))
        self.assertIsNotNone(goal_rewards.table(first))

    def test_the_word_players_see_selects_the_stored_intensity(self):
        self.assertEqual(parse('makina 强度 适当'), parse('makina 强度 均衡'))
        self.assertEqual(parse('makina 强度 适当').preference, '均衡')
        self.assertEqual(parse('makina 方向 适当').page_name, '用法')

    def test_gold_standing_has_its_own_label(self):
        self.assertEqual(label({}, dict(state='achieved', gold=True)), GOLDEN)
        self.assertEqual(label({}, dict(state='achieved', gold=False)), REACHED)
        self.assertNotEqual(label({}, dict(state='pending', met=False, gold=True)), GOLDEN)

    def test_a_plain_current_score_without_a_makina_identity_still_reads_its_grade(self):
        from taiko_bot.practice_status import current_values
        def value(action, **record):
            action = dict(action, actionId='a', chart_id='c')
            item = dict(state='present', source='wahlap', record=dict(
                dict(high_score=0, best_score_rank=0, stage_cnt=9, clear_cnt=9, full_combo_cnt=0, dondaful_combo_cnt=0), **record))
            return current_values([action], {'c': item})['a']['gold']
        pb = dict(card(), lifecycle=dict(field='high_score', threshold=900000))
        self.assertEqual([value(pb, high_score=s) for s in (899000, 939900, 940000)], [False, False, True])
        crown = dict(card('full_combo', 'crown', None), lifecycle=dict(field='full_combo_cnt', threshold=1))
        self.assertEqual([value(crown, full_combo_cnt=n, best_score_rank=r) for n, r in ((0, 8), (1, 6), (1, 7))],
                         [False, False, True])


class GoalWorld(unittest.TestCase):
    def world(self, *, active=True):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR'))
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name)
        self.week = week_start(self.w.now)
        if active:
            tables = patch.object(goal_rewards, 'TABLES', ((self.week, goal_rewards.TABLES[0][1]),))
            tables.start()
            self.addCleanup(tables.stop)
        self.sheet()
        return self.w

    def sheet(self):
        w = self.w
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def play(self, songs, **values):
        """One more play of each song; every other chart stays as it was."""
        w = self.w
        w.now += 120
        for row in w.rows:
            if row['song_no'] in songs:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                           update_datetime=iso(w.now - 20), **values)
        w.publish(w.now - 5)
        w.fx.offer(World.pool())
        self.sheet()

    def sql(self, query, *args):
        with sqlite3.connect(self.w.path) as db:
            return db.execute(query, args).fetchall()

    def goals(self, week=None):
        rows = self.sql("SELECT reference,exp,sand FROM reward WHERE kind='GoalReward' AND week=? ORDER BY id",
                        self.week if week is None else week)
        return [(json.loads(ref)['level'], json.loads(ref)['grade'], exp, sand) for ref, exp, sand in rows]

    def extras(self):
        return {r[0].rsplit('/', 1)[1] for r in self.sql("SELECT entitlement FROM reward WHERE kind='WeeklyExtra'")}


class GoalRewardTests(GoalWorld):
    def test_each_level_pays_its_own_amount(self):
        self.world()
        self.play({16}, high_score=820000)      # 巩固, no new best
        self.play({2}, high_score=905000)       # 900,000 goal
        self.play({18}, high_score=820000)      # 挑战 training
        self.assertEqual(self.goals(), [('daily', 'pass', 3, 3), ('growth', 'pass', 6, 6), ('stretch', 'pass', 12, 12)])
        self.assertEqual(self.extras(), {'first_play', 'three_levels'})

    def test_gold_at_once_and_a_later_upgrade_pay_the_same_total(self):
        self.world()
        self.play({2}, high_score=945000)
        self.play({10}, high_score=905000)
        self.play({10}, high_score=939900)
        self.assertEqual(self.goals(), [('growth', 'gold', 10, 10), ('growth', 'pass', 6, 6)])
        self.play({10}, high_score=940000)
        self.assertEqual(self.goals(), [('growth', 'gold', 10, 10), ('growth', 'pass', 6, 6), ('growth', 'gold', 4, 4)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='gold'"), [(1,)])
        self.play({10}, high_score=960000)
        self.assertEqual(len(self.goals()), 3)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='gold'"), [(1,)])

    def test_gold_in_a_later_week_adds_only_the_difference(self):
        w = self.world()
        self.play({2}, high_score=905000)
        w.now += WEEK
        self.play({2}, high_score=950000)
        self.assertEqual(self.goals(), [('growth', 'pass', 6, 6)])
        self.assertEqual(self.goals(self.week + WEEK), [('growth', 'gold', 4, 4)])
        self.assertIn('two_weeks', self.extras())

    def test_a_replay_alone_earns_no_goal_reward(self):
        self.world()
        self.play({2}, high_score=820000)
        self.assertEqual((self.goals(), self.extras()), ([], {'first_play'}))

    def test_settling_again_changes_nothing_and_profile_matches_the_ledger(self):
        self.world()
        self.play({2, 4, 6, 8, 10, 12, 16, 18}, high_score=970000, best_score_rank=5)
        before = self.sql('SELECT * FROM reward')
        self.sheet()
        self.w.publish(self.w.now + 1)
        self.w.now += 60
        self.sheet()
        self.assertEqual(self.sql('SELECT * FROM reward'), before)
        self.assertEqual(self.sql('SELECT exp,sand,bond FROM profile'),
                         self.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward'))
        self.assertEqual(self.extras(), {'first_play', 'three_levels', 'three_golds'})

    def test_the_cap_holds_and_play_tiers_are_untouched(self):
        w = self.world()
        table = dict(goal_rewards.TABLES[0][1], cap=25)
        with patch.object(goal_rewards, 'TABLES', ((self.week, table),)):
            self.play({2, 4, 6, 8, 10, 12, 16, 18, 19}, high_score=970000, best_score_rank=5)
        self.assertEqual(sum(row[2] for row in self.goals()), 25)
        # Nine charts: growth 75, three tiers of 10+15+20 EXP and 10+10+15 sand, exactly as before.
        self.assertEqual(self.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='WeeklyTier'"), [(45, 35)])

    def test_weeks_before_the_table_keep_their_old_payout(self):
        self.world(active=False)
        self.play({2, 18, 16}, high_score=970000)
        self.assertEqual((self.goals(), self.extras()), ([], set()))
        self.assertGreater(self.sql("SELECT COUNT(*) FROM practice_event WHERE kind='goal'")[0][0], 0)

    def test_facts_recorded_earlier_in_the_first_week_are_paid_on_the_next_settlement(self):
        self.world(active=False)
        self.play({2}, high_score=945000)
        self.assertEqual(self.goals(), [])
        with patch.object(goal_rewards, 'TABLES', ((self.week, goal_rewards.TABLES[0][1]),)):
            self.play({16}, high_score=820000)
        self.assertIn(('growth', 'gold', 10, 10), self.goals())

    def test_achievements_count_goals_once(self):
        w = self.world()
        self.play({2, 10, 18, 16}, high_score=945000)
        self.play({2, 10}, high_score=960000)
        with w.fx.reader.grant(w.fx.actor) as grant:
            result = w.engine.execute(grant, now=w.now, validate=grant.verify)
        counts = result['achievement_counts']
        self.assertEqual((counts['gold_pass'], counts['stretch_pass'], counts['three_level_week']), (4, 1, 1))
        self.assertTrue({'gold_pass_1', 'stretch_pass_1', 'three_level_week_1'} <= set(result['unlocked']))
        self.assertEqual(counts['practice'], 6)


class GoalPictureTests(GoalWorld):
    """Pages over the same world: what the player reads matches what was paid."""
    def page(self, text):
        from taiko_bot.makina.presentation import render
        from taiko_bot.makina.display_projection import project
        from taiko_bot.makina.display_catalog import load_catalog
        w, command = self.w, parse(text)
        with w.fx.reader.grant(w.fx.actor) as grant:
            state = w.engine.execute(grant, command.verb, now=w.now, validate=grant.verify, page_name=command.page_name)
            return render(project(command, state, load_catalog(grant._songs)))

    def test_week_rewards_and_practice_pages_show_levels_and_gold(self):
        self.world()
        self.play({2}, high_score=945000)
        week = self.page('makina 周计划').text
        for text in ('目标奖励 · 本周已得 10，上限 100', '轻松目标 · 达成 +3　金合格 +5', '适当目标 · 达成 +6　金合格 +10',
                     '挑战目标 · 达成 +12　金合格 +20', '开场鼓点 +5（已获得）', '三档齐鸣 +10（轻松、适当、挑战各达成一个）'):
            self.assertIn(text, week)
        rewards = self.page('makina 奖励').text
        self.assertIn('适当目标 · 金合格', rewards)
        self.assertIn('本周加成 · 开场鼓点', rewards)


if __name__ == '__main__':
    unittest.main()
