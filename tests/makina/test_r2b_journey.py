"""§13: one synthetic player from the first day to the anniversary, through public commands only."""
import asyncio
import os
import sqlite3
import tempfile
import unittest

from experience_r2b import DAY, START, WEEK, prepare, practise, walk
from taiko_bot.makina.presentation.image import available_font, render_text_image


class Journey(unittest.TestCase):
    def life(self, name, weeks=0):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.now = asyncio.run(prepare(temp.name, name, weeks))
        return self.now

    def say(self, text, *expected):
        reply = asyncio.run(self.now.say(text))
        self.assertIsNotNone(reply, text)
        for words in expected:
            self.assertIn(words, reply.text, text)
        if reply.card:
            self.assertGreater(len(render_text_image(reply, self.font).getvalue()), 5000)
        return reply

    def one(self, sql):
        with sqlite3.connect(self.now.path) as db:
            return db.execute(sql).fetchone()[0]

    font = available_font('/unused')

    def test_first_day_to_anniversary(self):
        life = self.life('新玩家')
        # A new player, the recommendation, and choosing what to play next.
        self.say('makina')
        self.say('makina 履历')
        life.sheet()
        self.say('makina 适用目标')
        self.say('makina 加入清单 推荐')
        self.say('makina 清单', '空清单')
        first_home = self.say('makina', '喜欢的歌也能成长')
        self.assertNotIn('先打一首推荐里的歌', first_home.text)
        self.assertFalse(first_home.screen.companion.options)
        # The first recommendation is basic practice. One session later there are real goals to line up.
        asyncio.run(practise(life))
        self.say('makina 结算')
        life.now += DAY
        life.sheet()
        self.say('makina 适用目标', '合成曲')
        self.say('makina 加入清单 推荐')
        first = self.say('makina 清单', '合成曲')
        self.assertIn('加入清单后还没有新成绩', first.text)
        # A synthetic score, trusted settlement, feedback, growth and bond.
        listed = [int(chart.split(':')[1]) for chart, in sqlite3.connect(life.path).execute(
            'SELECT chart FROM practice_checklist ORDER BY position')]
        for song in listed:
            life.now += 240
            life.play(song)
        life.now += 60
        life.publish(life.now - 5)
        self.say('makina 结算', '练习进度')
        self.assertGreater(self.one('SELECT exp FROM profile'), 0)
        self.assertGreater(self.one('SELECT COUNT(*) FROM reward'), 0)
        before = self.one('SELECT COUNT(*) FROM reward')
        self.say('makina 结算')
        self.assertEqual(self.one('SELECT COUNT(*) FROM reward'), before)
        self.assertNotEqual(self.say('makina 清单').text, first.text)
        self.say('makina 羁绊', '羁绊')
        self.say('makina 故事 1', '桌上的两根鼓棒')
        # A personal memory: open, keep, preview, cancel, share.
        number = self.one('SELECT number FROM personal_memory ORDER BY number LIMIT 1')
        self.say(f'makina 回忆卡 {number}')
        self.say(f'makina 收藏回忆 {number}')
        self.say(f'makina 分享 回忆 {number}')
        self.say('makina 取消分享', '这次不分享')
        self.say(f'makina 分享 回忆 {number}')
        self.assertTrue(self.say('makina 确认分享').card)
        # A letter that reads the same every time, and the next list made from it.
        for index in range(1, 5):
            asyncio.run(life.week(index))
        life.now = START + 5 * WEEK + 10 * 3600
        letter = self.say('makina 回信', '真希奈')
        life.now += 2 * DAY
        again = self.say('makina 回信')
        self.assertEqual(again.card.transcript(), letter.card.transcript())
        self.assertIn('本次入账（含补记） · 羁绊 +3', again.text)
        self.assertNotIn('本次入账', self.say('makina 回信').text)
        self.assertEqual(self.one("SELECT COUNT(*) FROM makina_review WHERE kind='week' AND start_at="
                                  f'{START + 4 * WEEK}'), 1)
        self.say('makina 清空清单')
        self.say('makina 加入清单 推荐')
        self.say('makina 月报', '1 月')
        # Exchange and wear, once. The next pages follow.
        for index in range(5, 12):
            asyncio.run(life.week(index))
        wanted = sqlite3.connect(life.path).execute('SELECT COUNT(*),SUM(price) FROM purchase').fetchone()
        self.assertGreater(wanted[0], 0)
        self.assertEqual(self.one('SELECT sand FROM profile') - wanted[1] >= 0, True)
        # The first season has ended: its chapter, its theme in the archive, and a purchase across seasons.
        life.now = START + 12 * WEEK + 10 * 3600
        self.say('makina 季度 1', '第 1 章')
        self.say('makina 主题', '第 2 季')
        self.say('makina 档案商店', '冬日暖雪')
        async def save_up():
            pass
        life.spend = save_up
        for index in range(12, 20):
            asyncio.run(life.week(index))
        life.now = START + 20 * WEEK
        if not self.one("SELECT COUNT(*) FROM inventory_entitlement WHERE item_id='winter_palette'"):
            self.say('makina 商品 301', '初雪蓝')
            self.say('makina 兑换 301', '兑换成功')
        spent = self.one('SELECT SUM(price) FROM purchase')
        self.say('makina 兑换 301', '没有重复扣款')
        self.assertEqual(self.one('SELECT SUM(price) FROM purchase'), spent)
        self.say('makina 装备 301')
        self.assertEqual(self.say('makina').screen.theme.palette, 'winter_palette')
        # The anniversary letter and its share card.
        life.now = START + 366 * DAY + 12 * 3600
        asyncio.run(practise(life))
        self.say('makina 结算')
        self.say('makina 周年', '1 周年')
        self.say('makina 分享 周年')
        self.say('makina 确认分享')
        self.say('makina 成长对照')

    def test_every_button_of_a_season_old_account_works(self):
        life = self.life('综合练习', 12)
        broken = []

        def seen(command, reply):
            if '暂时没能打开' in reply.text or not reply.text.strip():
                broken.append(command)
            labels = [label for label, _ in reply.controls]
            if len(set(labels)) != len(labels) or not all(labels) or len(labels) > 10:
                broken.append((command, labels))
        pages = asyncio.run(walk(life, seen=seen))
        self.assertEqual(broken, [])
        self.assertGreater(len(pages), 120)
        dead = [command for command, reply in pages.items() if reply is None]
        self.assertLessEqual(set(dead), {'推荐歌曲', 'taikoupdate', '推荐歌曲 换一批', '更新hiroba'})


if __name__ == '__main__':
    unittest.main()
