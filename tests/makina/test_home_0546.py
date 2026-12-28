"""Official QQ home, private/group keyboards, and the week opening fence."""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import test_buttons_0522 as transport
from test_hotfix_0521 import packet
from taiko_bot.makina.reward_weeks import WEEK
from taiko_bot.makina.release_calendar import ANCHOR

KEYS = (('和我聊聊', 'makina 聊聊'), ('本周成长', 'makina 周计划'), ('挑首歌', 'makina 挑首歌'),
        ('练习清单', 'makina 清单'), ('星砂商店', 'makina 商店'), ('我的衣橱', 'makina 衣橱'),
        ('羁绊故事', 'makina 羁绊故事'), ('回忆相册', 'makina 回忆相册'),
        ('更新并结算', 'makina 更新并结算'), ('更多玩法', 'makina 更多'))
UNREAD = (*KEYS[:7], ('新回信', 'makina 新回信'), *KEYS[8:])


class Home(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = transport.Buttons.asyncSetUp
    ask = transport.Buttons.ask
    pick = transport.Buttons.pick
    rows = transport.Buttons.rows

    def assert_home(self, reply, expected):
        self.assertEqual(reply.controls, expected)
        self.assertEqual(reply.keyboard, expected)
        self.assertIn(reply.screen.companion.primary, expected)
        self.assertIn('下一步 · ' + reply.screen.companion.primary[0], reply.text)
        self.assertNotIn('发送指令', reply.text)
        self.assertFalse(reply.caption)

    async def test_stable_board_and_all_submenus(self):
        w = self.w
        before = w.fx.store.events()
        for kind in ('group', 'c2c'):
            with patch('taiko_bot.makina.sync_settle.run', new_callable=AsyncMock) as sync:
                home = await self.ask('makina', kind=kind)
                self.assert_home(home, KEYS)
                normal, ink = await packet(w, home, kind, None)
                fallback, _ = await packet(w, home, kind, None, 'render')
                self.assertEqual(normal['keyboard'], fallback['keyboard'])
                self.assertIn('下一步 · ' + home.screen.companion.primary[0], ink)
                board = normal['keyboard']['content']['rows']
                self.assertEqual([len(r['buttons']) for r in board], [2] * 5)
                self.assertTrue(all(b['action']['enter'] and not b['action']['reply']
                                    for r in board for b in r['buttons']))
                for label, command in KEYS:
                    self.assertEqual(self.pick(home, label), command)
                pick = await self.ask(self.pick(home, '挑首歌'), kind=kind)
                self.assertEqual(pick.keyboard[:4], (('最近练过', 'makina 自主练习'), ('推荐目标', 'makina 适用目标'),
                                                     ('推荐歌曲', '推荐歌曲'), ('练习偏好', 'makina 偏好')))
                more = await self.ask(self.pick(home, '更多玩法'), kind=kind)
                for name in ('练习菜单', '成长菜单', '往来菜单', '收藏菜单'):
                    submenu = await self.ask(self.pick(more, name), kind=kind)
                    self.assertEqual(submenu.card.title, name)
                    self.assertEqual(len(submenu.keyboard), 10)
                    self.assertEqual(self.pick(submenu, '更多玩法'), 'makina 更多')
                self.assertEqual(self.pick(more, '只结算已有成绩'), 'makina 结算')
                self.assert_home(await self.ask(self.pick(more, '返回主页'), kind=kind), KEYS)
                self.assertIn('makina 成长礼物', dict((await self.ask('makina 羁绊故事', kind=kind)).keyboard).values())
                album = await self.ask('makina 回忆相册', kind=kind)
                self.assertNotIn('季度纪念卡', dict(album.keyboard))
                self.assertEqual(self.pick(album, '固定纪念册'), 'makina 回忆')
                self.assertNotIn('看看这张卡', dict(album.keyboard))
                sync.assert_not_awaited()
        self.assertEqual(w.fx.store.events(), before)

    async def test_first_visit_without_a_score_never_requests_an_update(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = transport.Room(temp.name, sheet_at=ANCHOR + 900, empty=True)
        with patch('taiko_bot.makina.sync_settle.run', new_callable=AsyncMock) as sync:
            home = await self.ask('makina')
            self.assert_home(home, KEYS)
            self.assertEqual(home.screen.companion.primary, KEYS[8])
            self.assertIn('先记下成绩起点', home.text)
            choice = await self.ask(self.pick(home, '挑首歌'))
            self.assertEqual(self.pick(choice, '推荐歌曲'), '推荐歌曲')
            self.assertFalse(self.rows('SELECT * FROM practice_target'))
            sync.assert_not_awaited()

    async def test_week_boundary_failure_retry_and_other_pages(self):
        w = self.w
        w.now = ANCHOR + WEEK - 1
        self.assert_home(await self.ask('makina'), KEYS)
        self.assertEqual(self.rows('SELECT count(*) FROM makina_review'), [(0,)])
        w.now += 1
        self.assert_home(await self.ask('makina'), UNREAD)
        private = await self.ask('makina 主页', kind='c2c')
        self.assert_home(private, UNREAD)
        self.assertEqual(self.rows('SELECT count(*) FROM makina_review'), [(0,)])
        button = self.pick(private, '新回信')

        async def lost(reply):
            self.assertIn('12月28日 至 1月3日', reply.text)
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            await self.ask(button, send=lost, kind='c2c')
        self.assertEqual(self.rows("SELECT start_at FROM makina_review WHERE kind='week'"), [(ANCHOR,)])
        self.assertEqual(self.rows("SELECT subject FROM makina_visit WHERE page='回信'"), [])
        with sqlite3.connect(w.path) as conn:
            conn.execute("""CREATE TRIGGER fail_review BEFORE INSERT ON makina_visit
                            WHEN NEW.page='回信' BEGIN SELECT RAISE(ABORT, 'synthetic ACK fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.ask(button, kind='c2c')
        with sqlite3.connect(w.path) as conn:
            conn.execute('DROP TRIGGER fail_review')
        self.assertEqual(self.rows("SELECT subject FROM makina_visit WHERE page='回信'"), [])
        await self.ask('makina 月报')
        await self.ask('makina 回忆相册')
        self.assert_home(await self.ask('makina 主页'), UNREAD)
        letter = await self.ask(button, kind='c2c')
        self.assertIn('12月28日 至 1月3日', letter.text)
        self.assertEqual(self.pick(letter, '回忆相册'), 'makina 回忆相册')
        self.assertEqual(self.rows("SELECT subject FROM makina_visit WHERE page='回信'"), [(f'week/{ANCHOR}',)])
        self.assert_home(await self.ask('makina 主页'), KEYS)
        self.assertIn('暂时没有未读回信', (await self.ask(button)).text)

    async def test_unopened_letter_from_catch_up_is_independent(self):
        self.w.now = ANCHOR + 2 * WEEK + 20
        self.assert_home(await self.ask('makina'), UNREAD)
        latest = await self.ask('makina 新回信')
        self.assertIn('1月4日 至 1月10日', latest.text)
        self.assert_home(await self.ask('makina 主页'), UNREAD)
        first = await self.ask('makina 新回信')
        self.assertIn('12月28日 至 1月3日', first.text)
        self.assert_home(await self.ask('makina 主页'), KEYS)

    async def test_return_at_midnight_does_not_settle_or_consume_the_week_change(self):
        self.w.now = ANCHOR + WEEK - 1
        back = self.pick(await self.ask('makina 更多'), '返回主页')
        rewards = self.rows('SELECT * FROM reward ORDER BY id')
        plays = self.rows('SELECT * FROM practice_event ORDER BY id')
        cursor = self.rows('SELECT * FROM practice_sync_cursor')
        self.w.now += 1
        with patch('taiko_bot.makina.growth_sync.synchronize', side_effect=AssertionError('implicit settlement')):
            home = await self.ask(back)
            self.assert_home(home, UNREAD)
            self.assertFalse(self.rows("SELECT 1 FROM makina_review WHERE kind='week'"))
            letter = await self.ask(self.pick(home, '新回信'))
            self.assertIn('12月28日 至 1月3日', letter.text)
            album = await self.ask(self.pick(letter, '回忆相册'))
            self.assertEqual(album.card.title, '回忆相册')
            self.assert_home(await self.ask(self.pick(album, '返回主页')), KEYS)
        self.assertEqual(self.rows('SELECT * FROM reward ORDER BY id'), rewards)
        self.assertEqual(self.rows('SELECT * FROM practice_event ORDER BY id'), plays)
        self.assertEqual(self.rows('SELECT * FROM practice_sync_cursor'), cursor)
        await self.ask('makina 结算')
        self.assertEqual(self.rows('SELECT week FROM practice_sync_cursor'), [(ANCHOR + WEEK,)])
        self.assertEqual(self.rows('SELECT * FROM reward ORDER BY id'), rewards)

    async def test_new_scores_still_require_explicit_settlement_on_monday(self):
        self.w.now = ANCHOR + WEEK
        self.w.practice(10, high_score=945000)
        rewards = self.rows('SELECT * FROM reward ORDER BY id')
        plays = self.rows('SELECT * FROM practice_event ORDER BY id')
        for command in ('makina 主页', 'makina 新回信', 'makina 挑首歌', 'makina 回忆相册'):
            blocked = await self.ask(command)
            self.assertEqual(self.pick(blocked, '更新进度'), 'makina 结算')
            self.assertEqual(self.pick(blocked, '返回原页'), command)
        self.assertEqual(self.rows('SELECT * FROM reward ORDER BY id'), rewards)
        self.assertEqual(self.rows('SELECT * FROM practice_event ORDER BY id'), plays)
        self.assertFalse(self.rows("SELECT 1 FROM makina_review WHERE kind='week'"))

    async def test_closet_has_titles_before_and_after_removing_clothes(self):
        transport.savings_more(self.w)
        quote = await self.ask('makina 商品 301')
        paid = await self.ask(self.pick(quote, '确认兑换'))
        await self.ask(self.pick(paid, '换上'))
        full = await self.ask('makina 衣橱')
        self.assertEqual(len(full.keyboard), 10)
        self.assertEqual(self.pick(full, '称号'), 'makina 称号')
        self.assertNotIn('makina 称号', full.text)
        self.assertEqual(self.pick(full, '主题与收藏'), 'makina 收藏菜单')
        empty = await self.ask(self.pick(full, '全部卸下'))
        self.assertEqual(self.pick(empty, '称号'), 'makina 称号')
        self.assertNotIn('makina 称号', empty.text)
        self.assertEqual(self.pick(empty, '本季主题'), 'makina 主题')
        self.assertFalse(self.rows('SELECT * FROM equipped_item'))
