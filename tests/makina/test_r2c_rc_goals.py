"""Revalidate previously selected charts against their own receipts and evidence after changes."""
import unittest

from experience import iso
import test_r2c_goals_bindings as bindings
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
from taiko_bot.makina import checklist, checklist_evidence
from taiko_bot.makina.display_catalog import load_catalog


class ExistingList(unittest.TestCase):
    def original(self):
        case = bindings.OriginalGoal()
        self.addCleanup(case.doCleanups)
        case.setUp()
        return case

    def own(self):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        w = c.setup_world(rows=2)
        c.ask()
        c.sync(1, high_score=850000)
        self.assertIn('自选 · 编号 1', c.ask('makina 加入清单 自主 1'))
        return c, w

    def test_foreign_list_keeps_its_number_and_only_its_issuer_can_confirm_gold(self):
        for keep, renew in ((False, True), (True, False), (False, False)):
            with self.subTest(keep=keep, renew=renew):
                o = self.original()
                c = o.case
                self.assertIn('还差 500 分', c.ask('makina 加入清单 目标 1'))
                before = c.sql('SELECT * FROM practice_checklist')
                o.switch(keep=keep, renew=renew)
                c.sync(1, high_score=950000)
                for cmd in ('清单', '加入清单 延续', '延续清单'):
                    result = c.ask('makina ' + cmd)
                    self.assertIn('暂不可用 · 编号 1', result)
                    for token in ('普通目标', '合成曲 1', '899,500', '950,000', '最佳多了', '延续 · 编号', '已经在清单里'):
                        self.assertNotIn(token, result)
                with o.fx.reader.grant(o.fx.actor) as grant, o.w.engine.ledger.snapshot() as conn:
                    catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
                    self.assertIsNone(checklist.first_open(conn, grant, catalog, now=o.w.now))
                    self.assertEqual(checklist.status(conn, grant, o.w.now), (0, 0, 0))
                self.assertEqual(c.sql('SELECT * FROM practice_checklist'), before)
                self.assertEqual(o.paid(), [])
                if keep:
                    o.fx.actor = o.a
                    self.assertIn('拿到金合格', c.ask('makina 清单'))
                    self.assertEqual(o.paid(), [(10, 10)])
                    self.assertEqual(c.sql('SELECT count(slot) FROM weekly_reward_opportunity'), [(1,)])

    def test_other_platform_on_both_sides_does_not_hide_a_verified_play(self):
        c, w = self.own()
        first, second = w.fx.actor, 'qq_official:qa-second'
        w.fx.state.records = [(2, second, w.fx.player, 1, 1, w.fx.source, 0), *w.fx.state.records]
        w.fx.actor = second
        c.sync()
        c.ask()
        for n, actor in enumerate((second, first, second)):
            w.fx.actor = actor
            c.sync(1, high_score=860000 + n * 1000)
            page = c.ask('makina 清单')
            if actor == second:
                self.assertIn('暂不可用', page)
        w.fx.actor = first
        page = c.ask('makina 清单')
        self.assertIn('最佳多了 1,000 分', page)
        self.assertNotIn('还没有新成绩', page)
        self.assertIn('已经清空', c.ask('makina 延续清单'))
        self.assertFalse(c.sql('SELECT * FROM practice_target'))

    def test_an_unverifiable_original_receipt_cannot_stay_on_the_list(self):
        o = self.original()
        c = o.case
        c.ask('makina 加入清单 目标 1')
        with o.w.engine.ledger.transaction() as conn:
            conn.execute('UPDATE practice_target SET started_at=started_at+1 WHERE id=1')
        self.assertIn('暂不可用', c.ask('makina 清单'))
        self.assertNotIn('899,500', c.ask('makina 加入清单 延续'))
        self.assertEqual(o.paid(), [])

    def test_explicit_gold_upgrade_cannot_block_a_real_continuation(self):
        o = self.original()
        c = o.case
        c.sync(1, 2, high_score=900000)
        c.ask()
        text = c.ask('makina 加入清单 目标 1')
        self.assertIn('挑战 · 编号 1', text)
        self.assertIn('离金合格线还差 40,000 分', text)
        with o.w.engine.ledger.transaction() as conn:
            conn.execute("UPDATE practice_checklist SET origin='goal/1',role='continue'")
        c.sync()
        o.issue('other', threshold=901000, song=2)
        c.sync(2, high_score=900590)
        c.ask()
        result = c.ask('makina 加入清单 延续')
        self.assertIn('挑战 · 编号 1', result)
        self.assertIn('延续 · 编号 2', result)
        self.assertIn('还差 410 分', result)
        self.assertEqual(c.sql('SELECT origin FROM practice_checklist WHERE position=101'), [('goal/1',)])
        self.assertEqual(o.paid(), [(6, 6)])

    def test_silent_edit_between_real_plays_is_not_part_of_the_gain(self):
        c, w = self.own()
        c.sync(1, high_score=860000)
        c.ask()
        w.rows[0].update(high_score=960000)
        c.sync()
        c.ask()
        c.sync(1)
        page = c.ask('makina 清单')
        self.assertIn('最佳多了 10,000 分', page)
        self.assertNotIn('110,000', page)
        c.sync(1, high_score=961000)
        self.assertIn('最佳多了 11,000 分', c.ask('makina 清单'))
        for table in ('practice_target', 'practice_target_exposure', 'practice_delivery_sync'):
            self.assertFalse(c.sql(f'SELECT * FROM {table}'))
        self.assertFalse(c.sql("SELECT id FROM reward WHERE kind='GoalReward'"))

    def test_list_does_not_borrow_the_clock_of_a_later_play_for_the_pb(self):
        for delay in (1, 20):
            with self.subTest(delay=delay):
                c, w = self.own()
                # A best dated before the edit, either inside the same
                # observation or in conflict with the previous one.
                c.sync(1, high_score=870000, highscore_datetime=iso(w.now - delay))
                result = c.ask('makina 清单')
                self.assertIn('有新的游玩记录', result)
                self.assertNotIn('最佳多了', result)
                self.assertIn('已经清空', c.ask('makina 延续清单'))

    def test_corrected_grade_and_gain_replace_provisional_result_but_not_its_payment(self):
        o = self.original()
        c, w = o.case, o.w
        c.ask('makina 加入清单 目标 1')
        c.sync()
        c.ask()
        c.sync(1, high_score=910000, best_score_rank=5, highscore_datetime=iso(w.now + 285))
        w.rows[0].update(high_score=960000, best_score_rank=7, highscore_datetime=iso(w.now + 285))
        c.sync()
        c.sync(1)
        c.sync()
        with interrupted_history(w):
            self.assertIn('拿到金合格', c.ask('makina 清单'))
        before = o.paid()
        c.sync()
        page = c.ask('makina 清单')
        self.assertIn('目标达成，最佳多了 10,500 分', page)
        self.assertNotIn('拿到金合格', page)
        self.assertEqual(before, [(10, 10)])
        self.assertEqual(o.paid(), before)

    def test_bounded_feedback_is_explicit_about_a_lower_bound(self):
        c, w = self.own()
        for n in range(1, checklist_evidence.GAIN_LIMIT + 4):
            c.sync(1, high_score=850000 + n * 100)
        result = c.ask('makina 清单')
        self.assertIn('最佳至少多了', result)
        self.assertEqual(c.count("kind='growth-pb'"), checklist_evidence.GAIN_LIMIT + 4)
        self.assertEqual(c.scalar('SELECT count(slot) FROM weekly_reward_opportunity'), 1)


def check_multi_goal_progress(test, c, w):
    from taiko_bot.makina import goal_suggestions

    def targets():
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
            choices = goal_suggestions.select(conn, grant, w.now, None, catalog=catalog)
            return {item.chart: item for item in choices}

    for row in w.rows:
        row.update(high_score=899500)
    c.sync()
    c.ask()
    w.fx.offer([practice.action(i) for i in (1, 2, 3)])
    w.deliver()
    c.ask()
    c.sync(2, high_score=939000)
    c.ask()
    for _ in range(5):
        c.sync(1, 2, 3)
    c.ask()
    held = targets()
    test.assertEqual(len(held), 3)
    test.assertTrue(all(item.stalled for item in held.values()))
    w.rows[0]['high_score'] = 899700
    w.rows[1]['high_score'] = 939500
    w.rows[2]['best_score_rank'] = 5
    c.sync()
    test.assertNotIn('推荐目标 · 适当', c.ask('makina'))
    test.assertTrue(all(item.stalled for item in targets().values()))
    test.assertNotIn('合成曲', c.ask('makina 清单'))
    test.assertNotIn('合成曲', c.ask('makina 聊聊 热身'))
    test.assertEqual(c.count("kind='growth-pb'"), 1)
    w.rows[0]['high_score'] = 899800
    w.rows[1]['high_score'] = 939600
    w.rows[2].update(full_combo_cnt=1, crown='gold')
    c.sync(1, 2, 3)
    c.ask()
    current = targets()
    test.assertEqual(set(held), set(current))
    test.assertTrue(all(item.daily for item in current.values()))
    test.assertEqual({item.gap for item in current.values()}, {200, 400, 500})
    test.assertTrue(current['song:2:course:4'].passed)
    test.assertEqual(c.count("kind='growth-pb'"), 3)
    test.assertEqual(c.count("kind='growth-crown'"), 1)
    test.assertEqual(c.sql("SELECT exp,sand FROM reward WHERE kind='GoalReward'"), [(6, 6)])


class RecentBreakthrough(unittest.TestCase):
    def test_mixed_gold_ordinary_and_crown_resume_only_on_real_progress(self):
        from taiko_bot.makina.release_calendar import ANCHOR, WEEK

        for now in (ANCHOR + 600, ANCHOR - WEEK):
            with self.subTest(now=now):
                c = practice.Practice()
                self.addCleanup(c.doCleanups)
                w = c.setup_world(rows=3, now=now)
                check_multi_goal_progress(self, c, w)
