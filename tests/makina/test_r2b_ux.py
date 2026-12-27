"""What a player reads after the second review: newest first, honest list results, one warm-up, named amounts."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from experience import iso
from experience_r2 import DAY
from test_r2b_letters import Correspondence as _Base, chart
from taiko_bot.makina import chapters, checklist, companion, goal_suggestions, shared_experience
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.qq import parse

Room = type('Room', (unittest.IsolatedAsyncioTestCase,), {
    name: getattr(_Base, name) for name in ('room', 'passive', 'sql', 'numbers', 'target', 'practice_at')})


class Listed(Room):
    def synced(self):
        """A hiroba player with one full capture since the goals were delivered."""
        w = self.room(source='hiroba')
        w.now += 3600
        w.publish(w.now - 5)
        self.passive()
        w.now += 600
        return w

    async def add(self, *songs):
        for song in songs:
            await self.w.reply(f'makina 加入清单 目标 {self.target(song)}')

    def outcomes(self):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return [row['outcome'] for row in checklist.attach(conn, grant, w.now)['rows']]

    def act(self, command):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as conn:
            return checklist.act(conn, grant, parse(command), w.now)

    def page(self):
        return self.sql("SELECT item_id FROM growth_memory WHERE kind='checklist'")

    async def test_played_before_and_synced_after_the_add_is_never_claimed(self):
        w = self.synced()
        added = w.now
        await self.add(10)
        w.now = added + DAY  # played some time since the capture before the add, seen only now
        w.practice(10, high_score=898900)
        self.passive()
        self.assertEqual(self.outcomes(), ['unsure'])
        text = (await w.reply('makina 清单')).text
        self.assertIn('有新成绩，说不准是加入前还是加入后打的', text)
        self.assertNotIn('最佳多了', text)
        self.act('makina 延续清单')
        self.assertEqual((self.numbers(), self.page()), ([(1, chart(10))], []))
        # The next capture starts after the add, so its plays do count.
        w.now += DAY
        w.practice(10, high_score=899000)
        self.passive()
        self.assertEqual(self.outcomes(), ['played'])
        self.assertIn('最佳多了 100 分', (await w.reply('makina 清单')).text)
        self.act('makina 确认清空清单')
        self.assertEqual(self.page(), [('',)])  # the list was finished, on no provable day

    async def test_a_goal_reached_around_the_add_stands_without_being_its_result(self):
        w = self.synced()
        await self.add(10)
        w.now += DAY
        w.practice(10, high_score=900500)
        self.passive()
        self.assertEqual(self.outcomes(), ['earlier'])
        text = (await w.reply('makina 清单')).text
        self.assertIn('这项目标已经达成，说不准是加入前还是加入后打的', text)
        self.act('makina 确认清空清单')
        self.assertEqual(self.page(), [])

    async def test_dated_plays_before_and_after_the_add(self):
        w = self.room()
        played = w.now + 3600
        w.now = played + DAY
        await self.add(10, 2)
        w.practice(10, when=played, high_score=898900)
        self.passive()
        self.assertEqual(self.outcomes(), ['', ''])
        w.practice(2, high_score=830000)
        w.practice(10, high_score=899000)
        last = w.now - 20
        with patch('taiko_bot.makina.memories._product_nodes', return_value=()):  # settlement did not notice
            self.passive()
        self.assertEqual((self.outcomes(), self.page()), (['played', 'played'], []))
        w.now += 3 * DAY
        self.act('makina 确认清空清单')
        self.assertEqual(self.page(), [(f'day/{last}',)])

    async def test_a_play_without_any_clock_proves_nothing(self):
        w = self.room()
        await self.add(10)
        w.now += DAY
        row = w.row(10)
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=900500, update_datetime=None)
        w.publish(w.now - 5)
        self.passive()
        self.assertNotIn(self.outcomes()[0], ('played', 'done', 'reached', 'gold'))
        self.act('makina 确认清空清单')
        self.assertEqual(self.page(), [])

    async def test_a_gain_over_several_plays_across_the_add_is_not_claimed(self):
        w = self.room()
        w.now += DAY
        await self.add(10)
        w.now += 120
        row = w.row(10)
        row.update(stage_cnt=row['stage_cnt'] + 3, high_score=898950, update_datetime=iso(w.now - 20))
        w.publish(w.now - 5)
        self.passive()
        self.assertEqual(self.outcomes(), ['played'])
        text = (await w.reply('makina 清单')).text
        self.assertIn('有新的游玩记录', text)
        self.assertNotIn('最佳多了', text)
        self.assertIn('当前最佳 898,950 分', text)

    async def test_current_best_and_stable_numbers(self):
        w = self.room()
        await self.add(10, 2)
        w.practice(6, high_score=830000)
        text = (await w.reply('makina 清单')).text
        self.assertIn('当前最佳 898,800 分 · 离普通目标还差 1,200 分', text)
        self.assertNotIn('起点', text)
        moved = await w.reply('makina 清单上移 2')
        self.assertIn('编号 2 放到最前面', moved.text)
        self.assertEqual(self.numbers()[0], (2, chart(2)))
        self.assertIn(('先练编号 1', 'makina 清单上移 1'), moved.controls)
        await w.reply('makina 移出清单 2')
        self.assertEqual(self.numbers(), [(1, chart(10))])


class Recent(Room):
    def late(self):
        """One sync brings an old, louder play together with today's."""
        w = self.w
        old = w.now + DAY
        w.now += 20 * DAY
        w.row(2).update(stage_cnt=9, clear_cnt=2, full_combo_cnt=1, high_score=960000, best_score_rank=5,
                        crown='gold', update_datetime=iso(old))
        w.practice(10, high_score=898900)
        self.passive()

    async def test_the_settlement_speaks_about_what_was_just_played(self):
        w = self.room()
        self.late()
        reply = await w.reply('makina 结算')
        self.assertIn('898,800 → 898,900', reply.text)
        self.assertNotIn('960,000', reply.text)
        # The older one is not lost: it gets the next turn.
        self.assertIn('960,000', (await w.reply('makina')).text)

    async def test_shared_experiences_are_read_newest_first(self):
        w = self.room()
        w.practice(12, high_score=830000)
        self.late()
        w.practice(6, high_score=830000)
        self.passive()
        text = (await w.reply('makina 共同经历')).text
        names = [f'合成曲 {song}' for song in (6, 10, 2)]
        self.assertEqual(sorted(names, key=text.index), names)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            rows = shared_experience.recent(conn, grant, w.now, limit=48)
            self.assertEqual([row.cursor for row in rows], sorted((row.cursor for row in rows), reverse=True))
            pages, before = [], None
            while page := shared_experience.recent(conn, grant, w.now, limit=1, before=before):
                pages += page
                before = page[-1].cursor
            self.assertEqual({row.key for row in pages}, {row.key for row in rows})
            self.assertEqual(len({row.cursor for row in pages}), len(pages))
            shown = shared_experience.newest_first(pages)
            self.assertEqual(len(shown), len({row.key for row in pages}))

    async def test_a_play_of_last_week_is_not_a_month_ago(self):
        w = self.room()
        w.practice(10, high_score=898900)
        self.passive()
        w.now += 5 * DAY
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            catalog = load_catalog(grant._songs)
            item = shared_experience.recent(conn, grant, w.now)[0]
            self.assertEqual(companion._memory_facts(item, catalog, w.now)['recent'], '前几天')
            for days in (7, 14):
                self.assertEqual(companion._memory_facts(item, catalog, w.now + (days - 5) * DAY)['recent'], '这两周里')
            self.assertNotIn('when', companion._memory_facts(item, catalog, w.now))
            self.assertIn('when', companion._memory_facts(item, catalog, w.now + 30 * DAY))


class WarmUp(Room):
    async def test_every_page_offers_the_same_easy_warm_up(self):
        # Keep the same star crossover on two reachable targets. The old 80,000 gap
        # is covered separately: neither song may now enter a session at that distance.
        w = self.room(delivered=False)
        for song in (2, 12):
            w.row(song)['high_score'] = 899000
        w.now += 60
        w.publish(w.now - 5)
        w.fx.offer(w.cards)
        w.deliver()
        self.passive()
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            catalog = load_catalog(grant._songs)
            warm = checklist.ideas(conn, grant, w.now, catalog)['warmup'].chart
            chosen = goal_suggestions.select(conn, grant, w.now, None, warmup=True, single=True, catalog=catalog)
            self.assertEqual(chosen[0].chart, warm)
            # Whatever the stars are, warming up is not harder than the challenge of the same session.
            for easy in (2, 12):
                stars = {key: replace(row, stars=4 if key == chart(easy) else 6 if key == chart(10) else 9)
                         for key, row in catalog.items()}
                found = goal_suggestions.session(conn, grant, w.now, None, catalog=stars)
                self.assertEqual((found.warmup.chart, found.challenge.chart), (chart(easy), chart(10)))
        name = catalog[warm].name
        self.assertIn(name, (await w.reply('makina 聊聊 热身')).text)
        self.assertIn(name, (await w.reply('makina 清单')).text.split('热身', 1)[1].split('挑战', 1)[0])


class Wording(Room):
    async def test_history_names_charts_and_amounts(self):
        w = self.room()
        await w.two_gold()
        w.practice(10, 12, 4, 8, 6, 18, high_score=960000, best_score_rank=5)
        await w.reply('makina 结算')
        first = await w.reply('makina 历史')
        self.assertIn(('下一页', 'makina 历史 2'), first.controls)
        pages, number = [first.text], 1
        while ('下一页', f'makina 历史 {number + 1}') in (reply := await w.reply(f'makina 历史 {number}')).controls:
            number += 1
            pages.append((await w.reply(f'makina 历史 {number}')).text)
        self.assertIn(('上一页', f'makina 历史 {number - 1}'), reply.controls)
        self.assertLessEqual(len(reply.controls), 10)
        text = '\n'.join(pages)
        self.assertIn('目标 · 金合格 · 经验和星砂各 +', text)
        self.assertRegex(text, r'金合格 · 经验和星砂各 \+\d+\n合成曲 2 · 鬼谱')
        self.assertIn('本周加成 · 开场鼓点 · 经验和星砂各 +5', text)
        self.assertNotIn('收下了对应档位', text)
        self.assertNotIn('EXP', text)

    async def test_week_rules_and_crowns_say_what_they_mean(self):
        w = self.room()
        week = (await w.reply('makina 周计划')).text
        self.assertNotIn('领取', week)
        self.assertIn('还没到第一个阶段', week)
        self.assertEqual(week.count('/100'), 1)
        self.assertLess(week.index('三档齐鸣'), week.index('规则说明'))
        for page in ('成就', '成就 4'):
            self.assertIn('以前的皇冠在「太鼓履历」', (await w.reply('makina ' + page)).text)
        self.assertNotIn('以前的皇冠', (await w.reply('makina 成就 1')).text)

    async def test_season_explains_more_goals_than_records(self):
        w = self.room()
        w.practice(10, 2, high_score=960000, best_score_rank=5)
        self.passive()
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            view = dict(chapters._season_view(conn, grant, None, w.now), voice='')
            catalog = load_catalog(grant._songs)
        for goals, shown in ((3, True), (2, False), (0, False)):
            payload = dict(view['payload'], records=2, goals=goals)
            facts = chapters._project_season(dict(view, payload=payload), catalog).facts
            self.assertEqual('一次练习可以同时达成几个目标。' in facts, shown)

    async def test_letter_names_the_correct_hand_entered_commands(self):
        w = self.room()
        self.practice_at(w.now + 3600, 10, high_score=898900)
        self.w.now += 7 * DAY
        letter = await w.reply('makina 回信')
        for label, command in letter.controls:
            if '加入清单 目标' in command:
                self.assertIn(f'{label}「{command}」', letter.text)
        labels = [label for label, command in letter.controls if '加入清单 目标' in command]
        self.assertTrue(labels)
        for label in labels:
            self.assertIn(f'「{label}」', letter.text)

    async def test_practice_tags_and_a_first_play(self):
        w = self.room()
        reply = await w.reply('makina 任务')
        self.assertIn('普通目标 · ', reply.text)
        self.assertIsNotNone(reply.screen)
        pages = [(await w.reply(f'makina 任务 {page}')).text for page in (1, 2, 3)]
        self.assertIn('第一次打这张谱，要拿到金雅以上', '\n'.join(pages))
        self.assertNotIn('零分起步', '\n'.join(pages))


if __name__ == '__main__':
    unittest.main()
