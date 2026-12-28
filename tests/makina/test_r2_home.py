"""Run the complete QQ journey, including money and the negative cases, in disposable stores."""
from datetime import datetime
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from r2_performance import cost, fill_history
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start
from taiko_bot.makina.service import settle_for_sheet


class HomeTests(unittest.IsolatedAsyncioTestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = Room(temp.name, **options)
        return self.w

    def sql(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def paid(self):
        return self.sql('SELECT week,kind,exp,sand,bond,entitlement FROM reward ORDER BY id')

    def passive(self):
        w = self.w
        return settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    async def test_two_gold_normal_then_upgrade_and_new_advice(self):
        w = self.room()
        await w.two_gold()
        suggestions = await w.reply('我的真希奈')
        self.assertEqual(suggestions.controls[2], ('挑首歌', 'makina 挑首歌'))
        self.assertIn('挑首歌 → 推荐目标', suggestions.text)
        self.assertIn('还差一张不同谱面的金合格', suggestions.text)
        self.assertIn('三档齐鸣 2/3 · 还差挑战档', suggestions.text)
        for word in ('合成曲 10', '当前最佳 898,800 分', '普通目标 · 900,000 分 · 还差 1,200 分',
                     '金合格 · 940,000 分 · 还差 41,200 分', '同时补齐两项周加成'):
            self.assertIn(word, suggestions.text)
        old = self.paid()
        held = w.fx.store.held_receipt()
        before = self.sql('SELECT id,baseline,status,started_at FROM practice_target ORDER BY id')
        pick = await w.reply(suggestions.controls[2][1])
        self.assertEqual(dict(pick.controls)['推荐目标'], 'makina 适用目标')
        eligible = await w.reply(dict(pick.controls)['推荐目标'])
        self.assertLess(eligible.text.index('合成曲 10'), eligible.text.index('合成曲 8'))
        self.assertIn('全连并取得紫雅以上，或全良', eligible.text)
        self.assertIn('刷新当前最佳', eligible.text)
        self.assertEqual(eligible.text.count('同时补齐两项周加成'), 1)
        self.assertIn('taikoupdate', eligible.text)
        self.assertEqual(eligible.controls[0][1], 'taikoupdate')
        self.assertIn('下一页「makina 适用目标 2」', eligible.text)
        self.assertLess(eligible.text.index('taikoupdate'), eligible.text.index('makina 结算'))
        self.assertIn(('查看练习进度', 'makina 结算'), eligible.controls)
        self.assertIn('第 2/', (await w.reply('makina 适用目标 2')).text)
        self.assertEqual(self.paid(), old)
        self.assertEqual(before, self.sql('SELECT id,baseline,status,started_at FROM practice_target ORDER BY id'))
        self.assertEqual(held, w.fx.store.held_receipt())

        w.practice(10, high_score=900000)
        ordinary = await w.reply('makina 结算')
        self.assertIn('挑战目标达成', ordinary.text)
        self.assertIn('金合格 · 940,000 分 · 还差 40,000 分', ordinary.text)
        self.assertIn('三档齐鸣 3/3 · 已获得 +10', ordinary.text)
        self.assertIn('本次入账 · 经验 +32 · 星砂 +32', ordinary.text)
        self.assertIn('阶段奖励各 +10、目标奖励各 +12、周加成各 +10', ordinary.text)
        self.assertIn('金色三重奏 2/3', ordinary.text)
        self.assertNotIn('同时补齐', ordinary.text)
        self.assertEqual(ordinary.screen.bonus.earned, 27)
        w.practice(10, high_score=940000)
        won = await w.reply('makina 结算')
        self.assertIn('金色三重奏 3/3 · 已获得 +15', won.text)
        self.assertIn('本次入账 · 经验 +23 · 星砂 +23', won.text)
        self.assertIn('目标奖励各 +8、周加成各 +15', won.text)
        self.assertEqual(won.screen.bonus.earned, 35)
        self.assertEqual(won.screen.opportunities_used, 3)
        self.assertNotEqual(won.screen.companion.options[0].chart.name, '合成曲 10')
        self.assertNotIn('还差 1 张不同谱面', won.text)
        self.assertIn('900,000 → 940,000 分', won.text)
        self.assertEqual(sum(v[2] for v in self.paid() if v[-1] == 'continuous/weekly/three_golds'), 15)
        self.assertEqual(sum(v[2] for v in self.paid() if v[1] == 'GoalReward'), 35)
        after = self.paid()
        for command in ('makina', 'makina 结算', 'makina 适用目标', 'makina 周计划'):
            result = await w.reply(command)
            self.assertNotIn('本次入账', result.text)
            self.assertNotIn('第三张', result.text)
            self.assertNotIn('900,000 → 940,000 分', result.text)
        recap = await w.reply('makina 共同经历')
        self.assertIn('900,000 → 940,000 分', recap.text)
        self.assertEqual(after, self.paid())
        self.assertEqual(held, w.fx.store.held_receipt())

    async def test_one_play_can_really_finish_both_extras(self):
        w = self.room()
        await w.two_gold()
        self.assertIn('同时补齐', (await w.reply('makina')).text)
        w.practice(10, high_score=940000)
        reply = await w.reply('makina 结算')
        self.assertIn('三档齐鸣 3/3 · 已获得 +10', reply.text)
        self.assertIn('金色三重奏 3/3 · 已获得 +15', reply.text)
        self.assertNotIn('同时补齐', reply.text)
        self.assertEqual(reply.screen.profile.experience, 75)
        self.assertEqual(reply.screen.profile.sand, 75)

    async def test_gap_does_not_imply_feasible_candidate(self):
        w = self.room()
        await w.two_gold()
        for song in (8, 10, 18):
            w.fx.set_offered(song, False)
        reply = await w.reply('makina')
        self.assertIn('金色三重奏 2/3', reply.text)
        self.assertNotIn('同时补齐', reply.text)
        self.assertIn('金合格可补齐第三张不同谱面', reply.text)
        for song in (4, 6, 12, 19):
            w.fx.set_offered(song, False)
        for command in ('makina', 'makina 适用目标'):
            reply = await w.reply(command)
            self.assertNotIn('同时补齐', reply.text)
            self.assertNotIn('当前最佳', reply.text)
            self.assertIn('暂时没有', reply.text)
            menu = await w.reply(dict(reply.controls)['挑首歌']) if command == 'makina' else reply
            self.assertIn('推荐歌曲', dict(menu.controls).values())
            self.assertFalse(reply.screen.companion.options)

    async def test_home_never_depends_on_a_fresh_display_or_signs_a_card(self):
        w = self.room(delivered=False)
        before = w.fx.store.events()
        with patch.object(NativeGrant, 'actions', side_effect=AssertionError('new batch lookup')):
            for command in ('makina', 'makina 共同经历', 'makina 适用目标'):
                reply = await w.reply(command)
                self.assertFalse(reply.screen.companion.options)
                self.assertNotIn('合成曲', reply.text)
        self.assertFalse(self.sql('SELECT 1 FROM practice_target'))
        self.assertEqual(w.fx.store.events(), before)

    async def test_first_visit_and_legacy_do_not_invent_shared_history(self):
        w = self.room(empty=True)
        reply = await w.reply('makina')
        self.assertIn('你好，我是真希奈', reply.text)
        self.assertIn('推荐歌曲', reply.text)
        self.assertIn('下一步 · 更新并结算', reply.text)
        self.assertEqual(reply.screen.companion.update, 'taikoupdate')
        self.assertEqual(dict(reply.controls)['更新并结算'], 'makina 更新并结算')
        self.assertNotIn('履历起点', reply.text)
        self.assertIsNone(reply.screen.companion.moment)
        w = self.room(delivered=False)
        reply = await w.reply('makina')
        self.assertIn('履历起点 · 至少 18 张谱面已有成绩', reply.text)
        self.assertNotIn('一起练了', reply.text)
        self.assertIn('还没有可回看的共同经历', (await w.reply('makina 共同经历')).text)
        self.assertNotIn('履历起点', (await w.reply('makina')).text)

    async def test_full_budget_does_not_hide_goal_rewards_or_new_pb(self):
        w = self.room(spare=True)
        await w.reply('makina')
        w.practice(1, 2, 3, 4, 5, 6, 7, 8, 12, 14, 16, 18)
        self.passive()
        w.practice(10, high_score=898900)
        reply = await w.reply('makina')
        self.assertIn('本周奖励机会 12/12 · 剩余 0 次', reply.text)
        self.assertIn('基础奖励已满 · 目标奖励还可得', reply.text)
        self.assertIn('898,800 → 898,900 分', reply.text)
        self.assertEqual(reply.screen.notice.completed, 1)
        self.assertIn('100 分', reply.screen.companion.reaction)
        paid = reply.screen.bonus.earned
        self.assertLess(paid, 100)
        w.practice(10, high_score=940000)
        reply = await w.reply('makina 结算')
        self.assertGreater(reply.screen.bonus.earned, paid)
        self.assertEqual(reply.screen.opportunities_used, 12)

    async def test_full_goal_cap_reports_only_the_independent_extras(self):
        w = self.room(spare=True)
        await w.reply('makina')
        w.play()
        reply = await w.reply('makina')
        self.assertEqual(reply.screen.bonus.earned, 100)
        self.assertIn('目标奖励已满', reply.text)
        self.assertIn('已获得 +15', reply.text)
        self.assertIn('阶段奖励 · 经验 +100 · 星砂 +80', reply.text)
        self.assertIn('目标奖励各 +100、周加成各 +30', reply.text)
        self.assertNotIn('目标奖励还可得', reply.text)
        self.assertNotIn('还差 1 张不同谱面', reply.text)

    async def test_a_delayed_update_keeps_original_day_and_previous_week(self):
        w = self.room()
        await w.reply('makina')
        occurred = w.now + 180
        w.now += WEEK
        w.practice(10, when=occurred, high_score=940000)
        reply = await w.reply('makina 结算')
        self.assertIn(datetime.fromtimestamp(occurred, SHANGHAI).strftime('%Y.%m.%d'), reply.text)
        self.assertNotIn('今天达成', reply.text)
        self.assertIn('后来补上的记录', reply.text)
        self.assertIn('本次入账（含补记）', reply.text)
        self.assertIn('金色三重奏 0/3', reply.text)
        self.assertEqual(reply.screen.bonus.earned, 0)
        self.assertEqual({r[0] for r in self.paid()}, {week_start(occurred)})

    async def test_missing_evidence_reset_revoke_and_clock_never_suggest_a_score_gap(self):
        for case in ('missing', 'reset', 'future', 'revoked', 'ambiguous', 'no_delivery', 'unusable_name'):
            with self.subTest(case=case):
                w = self.room(name='publicationId' if case == 'unusable_name' else '')
                await w.reply('makina')
                row = w.row(10)
                if case == 'missing':
                    row.pop('best_score_rank')
                elif case == 'reset':
                    row['stage_cnt'] -= 1
                elif case == 'ambiguous':
                    w.rows.append(dict(row))
                elif case == 'no_delivery':
                    with sqlite3.connect(w.path) as conn:
                        conn.execute('DROP TRIGGER practice_target_exposure_no_DELETE')
                        conn.execute("DELETE FROM practice_target_exposure WHERE action='a10'")
                w.now += 300
                w.publish(w.now + (4000 if case == 'future' else -10))
                with patch.object(NativeGrant, 'action_statuses', new=revoked_statuses if case == 'revoked'
                                  else NativeGrant.action_statuses):
                    reply = await w.reply('makina 适用目标')
                self.assertNotIn('898,800', reply.text)
                self.assertNotIn('41,200', reply.text)

    async def test_a_different_goal_on_a_chart_already_gold_does_not_grant_a_third_chart(self):
        w = self.room()
        await w.two_gold()
        from test_native import action
        from test_r2b_goals import score
        # Compare equally close candidates, so the missing weekly level really is a tie breaker.
        # test_r2c_goals also replays the original single-card case and checks its displayed benefit.
        w.fx.offer([dict(action(2), actionId='again', target=946000,
                         lifecycle=dict(field='high_score', threshold=946000)),
                    score(3, 821000, ready='reasonable_stretch'), score(5, 820990, ready='ready_now'),
                    score(7, 820950, ready='ready_now')])
        w.deliver()
        result = await w.reply('makina 适用目标')
        self.assertTrue(self.sql("SELECT target FROM practice_target_exposure WHERE action='again'"))
        self.assertNotIn('合成曲 2 ·', result.text)
        self.assertEqual([goal.chart.name for goal in result.screen.companion.options[:3]],
                         ['合成曲 3', '合成曲 7', '合成曲 5'])
        self.assertIn('金色三重奏 2/3', result.text)
        w.practice(2, high_score=980000)
        result = await w.reply('makina 结算')
        self.assertIn('金色三重奏 2/3', result.text)
        self.assertNotIn('已获得 +15', result.text)

    async def test_matching_publication_id_cannot_turn_a_corrupt_observation_into_a_gap(self):
        w = self.room()
        await w.reply('makina')
        chart = 'song:10:course:4'
        with sqlite3.connect(w.path) as conn:
            raw, = conn.execute('SELECT observation FROM practice_observation WHERE chart=?', (chart,)).fetchone()
            changed = json.loads(raw)
            changed['record']['high_score'] = 899999
            changed['record']['stage_cnt'] += 1
            conn.execute('UPDATE practice_observation SET observation=? WHERE chart=?',
                         (json.dumps(changed), chart))
        for page in ('makina', 'makina 适用目标'):
            result = await w.reply(page)
            self.assertNotIn('899,999', result.text)
            self.assertNotIn('合成曲 10 ·', result.text)
            self.assertTrue(result.screen.companion.options)

    async def test_mismatched_proof_never_promises_a_third_gold(self):
        w = self.room()
        await w.two_gold()
        before = self.paid()
        with sqlite3.connect(w.path) as conn:
            conn.execute('DROP TRIGGER practice_event_no_UPDATE')
            event, detail = conn.execute("SELECT id,detail FROM practice_event WHERE kind='goal' LIMIT 1").fetchone()
        for field, changed in [('publication', 'unrelated'), ('previous', 'foreign'), ('reward_week', 0)]:
            with sqlite3.connect(w.path) as conn:
                conn.execute('UPDATE practice_event SET detail=? WHERE id=?',
                             (json.dumps(dict(json.loads(detail), **{field: changed})), event))
            reply = await w.reply('makina')
            self.assertIn('进度暂时无法核实', reply.text)
            self.assertNotIn('还差一张不同谱面的金合格', reply.text)
        self.assertEqual(before, self.paid())

    async def test_partial_week_evidence_hides_the_count_and_preserves_the_ledger(self):
        w = self.room()
        await w.two_gold()
        before = self.paid()
        # Simulate reading an incomplete historical source. No production
        # writer may perform either operation on the immutable event table.
        with sqlite3.connect(w.path) as conn:
            conn.execute('DROP TRIGGER practice_event_no_UPDATE')
            conn.execute("UPDATE practice_event SET detail='{}' WHERE kind='goal'")
        for page in ('makina', 'makina 适用目标', 'makina 周计划'):
            result = await w.reply(page)
            self.assertIn('进度暂时无法核实', result.text)
            self.assertNotIn('金色三重奏 2/3', result.text)
            self.assertNotIn('同时补齐', result.text)
        self.assertEqual(before, self.paid())

    async def test_normal_then_gold_next_week_only_pays_the_difference(self):
        w = self.room()
        await w.two_gold()
        w.practice(10, high_score=900000)
        await w.reply('makina 结算')
        w.now += WEEK
        renewed = await w.reply('makina')
        self.assertIn('金色三重奏 0/3', renewed.text)
        self.assertIn('40,000 分', renewed.text)
        w.practice(10, high_score=940000)
        result = await w.reply('makina 结算')
        self.assertIn('金色三重奏 1/3', result.text)
        self.assertIn('目标奖励各 +8、周加成各 +10', result.text)
        self.assertNotIn('后来补上的记录', result.text)
        self.assertEqual([r[2] for r in self.paid() if r[0] == week_start(w.now) and r[1] == 'GoalReward'], [8])

    async def test_weekly_progress_is_computed_from_play_and_previous_play_not_a_visit(self):
        w = self.room()
        await w.reply('makina')
        page = await w.reply('makina 周计划')
        self.assertIn('连周同行 +5（连续两周有练习） · 0/2', page.text)
        w.practice(2)
        page = await w.reply('makina 周计划')
        self.assertIn('开场鼓点 +5（已获得） · 1/1', page.text)
        self.assertIn('连周同行 +5（连续两周有练习） · 1/2', page.text)
        self.assertEqual(page.text.count('连周同行'), 1)
        w.now += WEEK
        self.assertIn('上周已有记录', (await w.reply('makina 状态')).text)
        w.practice(2)
        self.assertIn('连周同行 +5（已获得） · 2/2', (await w.reply('makina 周计划')).text)

    async def test_old_ledger_initializes_read_projection_without_changing_rewards(self):
        w = self.room()
        self.passive()
        old = self.paid()
        with sqlite3.connect(w.path) as conn:
            for table in ('makina_visit_event', 'makina_visit', 'makina_goal_hint'):
                conn.execute(f'DROP TABLE {table}')
        self.assertIn('898,800', (await w.reply('makina')).text)
        self.assertEqual(self.paid(), old)
        self.assertEqual(len(self.sql('SELECT id FROM makina_visit')), 1)
        self.assertFalse(self.sql('SELECT * FROM makina_goal_hint'))
        w.practice(10, high_score=898900)
        await w.reply('makina')
        self.assertTrue(self.sql('SELECT * FROM makina_goal_hint'))

    async def test_repeated_reads_with_a_completed_upgrade_do_not_walk_history(self):
        w = self.room()
        await w.two_gold()
        w.practice(10, high_score=900000)
        await w.reply('makina 结算')
        async def read_cost():
            with cost() as counts:
                reply = await w.reply('makina')
            self.assertIn('还差 40,000 分', reply.text)
            return counts
        first = await read_cost()
        fill_history(w.path, week_start(w.now)-WEEK*8, 8192)
        large = await read_cost()
        self.assertLess(large['steps'], first['steps']*3)
        self.assertLessEqual(large['sql'], first['sql'] + 2)
        self.assertLess(large['sql'], 64)


def revoked_statuses(grant, actions):
    from taiko_bot.portfolio.acceptance import digest
    return {digest(card): 'revoked' for card in actions}
