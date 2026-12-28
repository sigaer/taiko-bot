"""Authenticated self-practice journeys through the list, week and month projections."""
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from r2_performance import cost, fill_history
from scripts.makina.visit_metrics import Window
from scripts.makina.visit_metrics_qa import read_qa
from test_r2b_goals import score
import test_r2b_letters as cases
from test_r2b_letters import chart
from taiko_bot.makina import checklist, correspondence, voice
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.qq import parse
from taiko_bot.makina.release_calendar import ANCHOR, STARTS, WEEK


def buttons(reply):
    return [action for _, action in reply.controls if action.startswith('makina 加入清单 ')]


class PersonalList(unittest.IsolatedAsyncioTestCase):
    sql = cases.Correspondence.sql
    frozen = cases.Correspondence.frozen
    numbers = cases.Correspondence.numbers

    def room(self, *, now=ANCHOR + 120, **options):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.w = w = Room(folder.name, delivered=False, **options)
        w.now = now
        w.publish(w.now - 1)
        return w

    def test_only_valid_pages_and_unsigned_event_ids(self):
        for text in ('自主练习', '自主练习 2', '自主练习 第3页'):
            self.assertEqual(parse('makina ' + text).page_name, '自主练习')
        for raw in ('1', '#19', '9223372036854775807'):
            command = parse(f'makina 加入清单 自主 {raw}')
            self.assertEqual((command.verb, command.number, command.preference),
                             ('r2.list_add', int(raw.lstrip('#')), '自主'))
        for raw in ('', '0', '-1', '1 2', '1.2', '9223372036854775808', '9' * 250):
            self.assertEqual(parse(f'makina 加入清单 自主 {raw}').page_name, '用法')

    async def test_start_date_and_history_only_first_open(self):
        w = self.room(now=ANCHOR - 3600)
        before = await w.reply('makina 自主练习')
        self.assertIn(STARTS, before.text)
        self.assertFalse(buttons(before))
        w = self.room()
        home = await w.reply('makina')
        self.assertIn('下一步 · 挑首歌', home.text)
        pick = await w.reply(dict(home.controls)['挑首歌'])
        self.assertEqual(dict(pick.controls)['最近练过'], 'makina 自主练习')
        self.assertIn('练喜欢的歌也能成长', home.text)
        self.assertFalse(home.screen.companion.options)
        empty = await w.reply('makina 自主练习')
        self.assertIn('以前的成绩只作起点', empty.text)
        self.assertFalse(buttons(empty))
        for page in ('适用目标', '结算', '清单', '聊聊 热身', '共同经历'):
            self.assertNotIn('先打一首推荐里的歌', (await w.reply('makina ' + page)).text)
        for table in ('practice_target', 'practice_event', 'practice_target_exposure', 'reward'):
            self.assertFalse(self.sql(f'SELECT * FROM {table}'))

    async def test_week_to_list_to_month_with_no_recommendation(self):
        w = self.room()
        await w.reply('makina')
        w.practice(2, 3, high_score=831000)
        settled = await w.reply('makina 结算')
        self.assertIn('自主练习', settled.text)
        self.assertIn('基础成长 +16', settled.text)
        self.assertIn('自主练习', (await w.reply('makina 共同经历')).text)
        self.assertNotIn('本次入账', (await w.reply('makina 结算')).text)
        w.now += WEEK
        letter = await w.reply('makina 回信')
        self.assertIn('2 张谱都留下了自主练习记录', letter.text)
        self.assertNotIn('推荐目标 ·', letter.text)
        one, two = buttons(letter)
        self.assertTrue(all('加入清单 自主' in cmd for cmd in (one, two)))
        before = self.frozen()
        w.now += 10
        first = await w.reply(one, key='self-click')
        self.assertIn('自主练习 · 当前最佳 831,000 分', first.text)
        self.assertIsNone(await w.reply(one, key='self-click'))
        self.assertIn('已经在清单里', (await w.reply(one)).text)
        after = await w.reply('makina 回信')
        self.assertIn('已在清单里', after.text)
        self.assertEqual(buttons(after), [two])
        self.assertEqual(before, self.frozen())
        self.assertEqual(self.sql('SELECT role,target_id FROM practice_checklist'), [('free', None)])
        w.practice(int(self.numbers()[0][1].split(':')[1]), high_score=832000)
        self.assertIn('最佳多了 1,000 分', (await w.reply('makina 清单')).text)
        self.assertIn('已经清空', (await w.reply('makina 延续清单')).text)
        self.assertFalse(self.numbers())
        metrics = read_qa(w.fx.root, Window(ANCHOR + WEEK, ANCHOR, ANCHOR + 14 * WEEK))
        for key in ('letter_to_list', 'letter_to_play'):
            self.assertEqual((metrics[key]['eligible'], metrics[key]['hits']), (1, 1))
        w.now = max(w.now, correspondence._month(ANCHOR)[1] + 120)
        month = await w.reply('makina 月报')
        self.assertIn('2 张谱面留下了自主练习记录', month.text)
        self.assertIn('达成目标 0 个', month.text)
        for table in ('practice_target', 'practice_target_exposure', 'practice_observation', 'practice_delivery_sync'):
            self.assertFalse(self.sql(f'SELECT * FROM {table}'))
        self.assertFalse(self.sql("SELECT * FROM reward WHERE kind='GoalReward'"))

    async def test_home_invites_the_displayed_chart_only_and_never_issues_a_goal(self):
        w = self.room()
        first = await w.reply('makina')
        self.assertIn(('更新并结算', 'makina 更新并结算'), first.controls)
        self.assertEqual(first.screen.companion.update, 'taikoupdate')
        w.practice(2)
        home = await w.reply('makina')
        self.assertIn('合成曲 2', home.text)
        self.assertIn('开场鼓点', home.text)
        self.assertNotIn('金色三重奏', home.text)
        self.assertLessEqual(len(home.controls), 10)
        self.assertFalse(buttons(home))
        pick = await w.reply(dict(home.controls)['挑首歌'])
        self.assertIn('合成曲 2', pick.text)
        add, = buttons(pick)
        self.assertEqual(dict(pick.controls)['加入第 1 首'], add)
        before = self.frozen()
        await w.reply(add)
        self.assertEqual(self.numbers(), [(1, chart(2))])
        self.assertEqual(before, self.frozen())
        listed = await w.reply('makina 自主练习')
        self.assertIn('这页的歌都在清单里了', listed.text)
        self.assertIn('makina 清单', dict(listed.controls).values())
        self.assertFalse(buttons(listed))
        self.assertNotRegex(listed.text, '放进(?:下次|练习)清单吧')
        w.practice(2)
        next_home = await w.reply('makina')
        self.assertIn(('练习清单', 'makina 清单'), next_home.controls)
        self.assertEqual(next_home.screen.companion.primary, ('练习清单', 'makina 清单'))
        self.assertFalse(buttons(next_home))
        self.assertFalse(self.sql('SELECT * FROM practice_target'))
        self.assertFalse(self.sql('SELECT * FROM practice_target_exposure'))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM weekly_reward_opportunity'), [(1,)])

    async def test_no_time_across_monday_shows_a_record_without_a_week_in_both_first_replies(self):
        for command in ('makina', 'makina 结算'):
            with self.subTest(command=command):
                w = self.room(now=ANCHOR + WEEK - 3600)
                await w.reply('makina')
                w.now += 18000
                w.row(2).update(stage_cnt=10, high_score=940000, update_datetime=None)
                w.publish(w.now - 10)
                reply = await w.reply(command)
                self.assertIn('练习周无法确定', reply.text)
                self.assertIn('练习周无法确定', reply.screen.companion.moment.result)
                self.assertFalse(self.sql('SELECT * FROM weekly_reward_opportunity'))
                self.assertFalse(self.sql('SELECT * FROM practice_target'))

    async def test_no_pb_and_stable_identifiers_when_the_pages_change(self):
        w = self.room()
        await w.reply('makina')
        w.practice(1, 2, 3, 4, 5)
        await w.reply('makina 结算')
        w.practice(3)
        await w.reply('makina 结算')
        original = self.frozen()
        first = await w.reply('makina 自主练习')
        self.assertIn('多次练过这张谱', first.text)
        self.assertNotIn('提高了', first.text)
        self.assertEqual(first.text.count('合成曲 3 ·'), 1)
        self.assertIn('每周前 12 张', first.text)
        second = await w.reply(dict(first.controls)['下一页'])
        self.assertIn(('上一页', 'makina 自主练习 1'), second.controls)
        self.assertEqual(len(set(buttons(first) + buttons(second))), 5)
        for page in (first, second):
            self.assertLessEqual(len(page.controls), 10)
            check_visible(page.text, page.controls)
        self.assertEqual(self.frozen(), original)
        w.practice(8, high_score=828000)
        await w.reply('makina 结算')
        await w.reply(buttons(first)[0])
        self.assertEqual(self.numbers(), [(1, chart(3))])
        w.practice(3)
        feedback = await w.reply('makina 清单')
        self.assertIn('有新的游玩记录，最佳还是 820,000 分', feedback.text)
        self.assertNotIn('最佳多了', feedback.text)

    async def offer_after_playing(self):
        w = self.room()
        await w.reply('makina')
        w.practice(3, 5, high_score=899100)
        await w.reply('makina 结算')
        own = next(cmd for cmd in buttons(await w.reply('makina 自主练习')) if
                   self.sql('SELECT chart FROM practice_event WHERE id=?', int(cmd.split()[-1])) == [(chart(3),)])
        w.now += 60
        w.publish(w.now - 1)
        w.fx.offer([score(3)])
        w.deliver()
        return w, own

    async def test_a_free_entry_then_a_goal_uses_one_slot_and_one_entry_on_the_chart(self):
        w, original = await self.offer_after_playing()
        await w.reply(original)
        self.assertEqual(self.sql('SELECT target_id FROM practice_checklist'), [(None,)])
        official, = buttons(await w.reply('makina 适用目标'))
        self.assertIn('加入清单 目标', official)
        before = self.frozen()
        self.assertIn('已换成这个目标', (await w.reply(official)).text)
        self.assertIn('已经在清单里', (await w.reply(original)).text)
        self.assertEqual(self.frozen(), before)
        target = int(official.split()[-1])
        self.assertEqual(self.sql('SELECT target_id FROM practice_checklist'), [(target,)])
        w.practice(3, high_score=901000)
        self.assertIn('目标达成', (await w.reply('makina 清单')).text)
        w.practice(3, high_score=942000)
        self.assertIn('拿到金合格', (await w.reply('makina 清单')).text)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM weekly_reward_opportunity WHERE chart=?', chart(3)), [(1,)])
        self.assertEqual(self.sql("SELECT kind FROM practice_event WHERE target_id=? ORDER BY id", target),
                         [('goal',), ('gold',)])
        frozen = self.frozen()
        self.assertIn('已经拿到金合格', (await w.reply(official)).text)
        self.assertEqual(self.frozen(), frozen)

    async def test_a_mixed_letter_separates_choices_and_survives_a_delisting(self):
        w, _ = await self.offer_after_playing()
        await w.reply('makina')
        w.now += WEEK
        letter = await w.reply('makina 回信')
        official, own = buttons(letter)
        self.assertIn('推荐目标 · 写信时离普通目标还差 900 分', letter.text)
        self.assertIn('自主练习 · 这一周练过的谱面', letter.text)
        self.assertIn('加入清单 目标', official)
        self.assertIn('加入清单 自主', own)
        w.fx.set_offered(5, False)
        revised = await w.reply('makina 回信')
        self.assertIn('现在不能加入清单', revised.text)
        self.assertNotIn(own, buttons(revised))
        self.assertIn('没有找到这一项', (await w.reply(own)).text)
        self.assertFalse(self.numbers())
        # The two kinds of pointers can share an integer, but have distinct authorities.
        w.now += 20
        await w.reply(official)
        week = ANCHOR + WEEK
        metrics = read_qa(w.fx.root, Window(week, ANCHOR, week + 4 * WEEK))
        self.assertEqual(metrics['letter_to_list'], dict(hits=1, eligible=1, rate=1., pending=0))

    async def test_a_temporarily_unavailable_goal_is_never_replaced_by_a_replayed_self_button(self):
        w, own = await self.offer_after_playing()
        official, = buttons(await w.reply('makina 适用目标'))
        await w.reply(official)
        before = self.sql('SELECT * FROM practice_checklist')
        self.assertEqual(len(before), 1)
        # The recommendation cannot be followed on this read, but the self proof is still valid.
        with patch('taiko_bot.makina.goal_suggestions.by_id', return_value={}):
            self.assertIn('暂不可用', (await w.reply('makina 清单')).text)
            page = await w.reply(own)
            self.assertIn('原目标', page.text)
            self.assertEqual(self.sql('SELECT * FROM practice_checklist'), before)
        self.assertNotIn('暂不可用', (await w.reply('makina 清单')).text)

    async def test_nonplay_foreign_ids_and_rebinding_do_not_authorize_a_choice(self):
        w = self.room()
        await w.reply('makina')
        w.practice(2, high_score=829000)
        await w.reply('makina 结算')
        add, = buttons(await w.reply('makina 自主练习'))
        gain, = self.sql("SELECT id FROM practice_event WHERE kind='growth-pb'")
        with w.engine.ledger.transaction() as conn:
            conn.execute("INSERT INTO player VALUES('other',1,'x','x')")
            conn.execute('INSERT INTO practice_event(id,player,chart,kind,target_id,event_key,publication,grade,'
                         'occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at) '
                         "SELECT 7001,'other',chart,kind,target_id,event_key,publication,grade,"
                         'occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at '
                         "FROM practice_event WHERE kind='play' AND player=?", (w.fx.player,))
        for invalid in (gain[0], 7001, 9999):
            self.assertIn('没有找到这一项', (await w.reply(f'makina 加入清单 自主 {invalid}')).text)
        self.assertFalse(self.numbers())
        await w.reply(add)
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
        self.assertIn('没有找到这一项', (await w.reply(add)).text)
        self.assertNotIn(add, buttons(await w.reply('makina 自主练习')))
        stale = await w.reply('makina 清单')
        self.assertIn('目前不能选', stale.text)
        self.assertNotIn('829,000', stale.text)

    async def test_hiroba_crossing_the_add_is_not_a_list_result_or_a_voice_claim(self):
        w = self.room(source='hiroba')
        await w.reply('makina')
        w.practice(3, high_score=831000)
        await w.reply('makina 结算')
        choices = await w.reply('makina 自主练习')
        self.assertIn(('更新成绩', '更新hiroba'), choices.controls)
        await w.reply(buttons(choices)[0])
        w.practice(3, high_score=832000)
        with patch.object(voice, 'choose', wraps=voice.choose) as choose:
            uncertain = await w.reply('makina 清单')
            self.assertNotIn('checklist_done', [item.args[0] for item in choose.call_args_list])
        self.assertIn('说不准是加入前还是加入后', uncertain.text)
        self.assertNotIn('最佳多了', uncertain.text)
        await w.reply('makina 延续清单')
        self.assertEqual(len(self.numbers()), 1)
        w.practice(3, high_score=833000)
        self.assertIn('最佳多了 1,000 分', (await w.reply('makina 清单')).text)

    async def test_bounded_list_reads_ignore_old_history_and_unverified_padding(self):
        w = self.room()
        w.fx.offer([score(2)])
        w.deliver()
        await w.reply('makina')
        target, = buttons(await w.reply('makina 适用目标'))
        await w.reply(target)

        def measure():
            with cost() as counts, w.engine.ledger.snapshot() as conn, w.fx.reader.grant(w.fx.actor) as grant:
                self.assertEqual(checklist.status(conn, grant, w.now + 20), (1, 1, 0))
                self.assertEqual(checklist.attach(conn, grant, w.now + 20)['rows'][0]['outcome'], '')
            return counts

        before = measure()
        fill_history(w.path, ANCHOR - 5 * WEEK, 8192)
        # Padding is deliberately not trusted as a play. Do not run settlement on this fixture.
        with w.engine.ledger.transaction() as conn:
            conn.execute('INSERT INTO practice_event(id,player,chart,kind,event_key,publication,grade,'
                         'occurred_at,spec,detail,observed_at) '
                         "SELECT -id,player,chart,kind,'after/'||event_key,publication,grade,?,'{}','{}',? "
                         'FROM practice_event WHERE id<0', (w.now + 2, w.now + 5))
        after = measure()
        self.assertLess(after['steps'], 3 * before['steps'])
        self.assertLessEqual(after['sql'], before['sql'] + 2)
