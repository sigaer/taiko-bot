"""An interrupted archive can disprove a bookmarked milestone, never the bookmark."""
import json
import unittest

from test_r2b_goals import score
import test_r2c_final_parity as parity
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class ResetAlbum(unittest.TestCase):
    def signed(self, source='wahlap'):
        c, w = parity.FinalParity.opened(self, source=source)
        w.fx.offer([score(1), score(2)])
        w.deliver()
        c.ask()
        return c, w

    def test_corrected_card_stays_bookmarked_and_firsts_follow_only_surviving_evidence(self):
        for earlier, endpoint in ((835000, 955000), (820000, 915000), (835000, 850000)):
            with self.subTest(earlier=earlier, endpoint=endpoint):
                c, w = self.signed()
                c.sync(1, stage_cnt=12, high_score=earlier)
                c.sync(1, stage_cnt=9, high_score=endpoint, seconds=WEEK,
                       best_score_rank=6, full_combo_cnt=1, crown='gold')
                bookmark = 'SELECT memory_key,number,recorded_at,favorite_at FROM personal_memory ORDER BY number'
                with parity.interrupted_history(w):
                    c.ask()
                    before = c.ask('makina 收藏回忆 1')
                    self.assertIn('获得全连皇冠', before)
                    self.assertIn(f'{endpoint:,} 分', before)
                    kept, = c.sql(bookmark)
                    self.assertIsNotNone(kept[-1])
                    self.assertIn('获得全连皇冠', c.ask('makina 分享 回忆 1'))
                    paid = c.sql('SELECT * FROM reward ORDER BY id')
                    earned = c.sql('SELECT * FROM inventory_entitlement ORDER BY item_id')
                self.assertIn('重新预览', c.ask('makina 确认分享'))
                page = c.ask('makina 回忆卡 1')
                self.assertEqual(c.sql(bookmark), [kept])
                self.assertTrue(set(paid) <= set(c.sql('SELECT * FROM reward ORDER BY id')))
                self.assertTrue(set(earned) <= set(c.sql('SELECT * FROM inventory_entitlement ORDER BY item_id')))
                self.assertIn('已收藏', page)
                self.assertIn('2027.01.04', page)
                self.assertIn('第一次一起练习', page)
                if earlier > 820000:
                    self.assertIn('个人最佳 835,000 分', page)
                else:
                    self.assertNotIn('最佳', page)
                for text in (page, c.ask('makina 个人回忆 收藏'), c.ask('makina 分享 回忆 1')):
                    for stale in ('2027.01.11', f'{endpoint:,} 分', '金合格', '全连皇冠', '目标「'):
                        self.assertNotIn(stale, text)
                card = json.loads(c.scalar('SELECT detail FROM personal_memory WHERE number=1'))
                self.assertEqual(set(card['tags']), {'first_practice', 'pb'} if earlier > 820000 else {'first_practice'})
                self.assertNotIn('target', card)
                active = dict(c.sql('SELECT kind,chart FROM growth_memory'))
                self.assertIn('fc-pending', active)
                self.assertTrue({'fc', 'goal', 'gold'}.isdisjoint(active))
                counts = parity.audit.ProgressAudit.assert_history(c)
                self.assertEqual((counts['practice'], counts['score'], counts['fc']), (1, int(earlier > 820000), 0))
                # A real new FC and goal supply the witnesses for the same fixed pages.
                c.sync(2, high_score=965000, best_score_rank=7, full_combo_cnt=1, crown='gold')
                c.ask()
                c.ask()
                self.assertEqual(c.sql("SELECT kind,chart FROM growth_memory WHERE kind LIKE 'fc%' "
                                       "OR kind LIKE 'goal%' OR kind='gold' OR kind='gold-pending' ORDER BY kind"),
                                 [(key, 'song:2:course:4') for key in ('fc', 'goal', 'gold')])
                self.assertEqual(c.sql(bookmark)[0], kept)
                parity.audit.ProgressAudit.assert_history(c)

    def test_other_bookmarks_are_untouched_and_a_retired_play_is_not_an_anniversary(self):
        c, w = self.signed()
        c.sync(3, high_score=924000)
        c.ask('makina 收藏回忆 1')
        left = 'SELECT * FROM personal_memory WHERE number=1'
        real = c.sql(left)
        c.sync(1, stage_cnt=12)
        c.sync(1, stage_cnt=9, high_score=961000, seconds=WEEK, best_score_rank=7)
        with parity.interrupted_history(w):
            c.ask()
            self.assertIn('961,000', c.ask('makina 收藏回忆 2'))
            w.now += 30 * 86400
            c.ask()
            self.assertEqual(self.days(c), 2)
        c.ask()
        self.assertEqual(c.sql(left), real)
        self.assertEqual(self.days(c), 1)
        self.assertEqual(c.scalar("SELECT COUNT(favorite_at) FROM personal_memory"), 2)
        self.assertNotIn('961,000', c.ask('makina 回忆卡 2'))
        self.assertFalse(c.sql("SELECT 1 FROM personal_memory WHERE chart='song:1:course:4' AND occurred_at>=?",
                               ANCHOR + WEEK))
        self.assertFalse(c.sql("SELECT 1 FROM growth_memory WHERE kind='two_weeks'"))
        parity.audit.ProgressAudit.assert_history(c)

    @staticmethod
    def days(c):
        return json.loads(c.scalar("SELECT detail FROM personal_memory WHERE memory_key='met/30'"))['practice_days']

    def test_hiroba_goal_without_an_attendance_row_never_turns_into_a_fictitious_play(self):
        c, w = self.signed('hiroba')
        c.sync()
        c.ask()
        c.sync(1, stage_cnt=12, high_score=835000)
        c.sync(1, stage_cnt=9, high_score=955000, seconds=WEEK, best_score_rank=6)
        bookmark = 'SELECT memory_key,number,recorded_at,favorite_at FROM personal_memory ORDER BY number'
        with parity.interrupted_history(w):
            c.ask()
            self.assertIn('金合格', c.ask('makina 收藏回忆 1'))
            self.assertEqual(c.sql('SELECT kind FROM practice_event'), [('goal',)])
            kept, = c.sql(bookmark)
        c.sync()
        page = c.ask('makina 回忆卡 1')
        self.assertIn('个人最佳 835,000 分', page)
        self.assertNotIn('金合格', page)
        self.assertEqual(c.sql(bookmark), [kept])
        self.assertEqual(c.sql('SELECT occurred_at FROM personal_memory'), [(None,)])
        parity.audit.ProgressAudit.assert_history(c)

    def test_a_retracted_return_cannot_remain_a_long_pass_or_six_month_reunion(self):
        c, w = self.signed()
        c.sync(1, high_score=830000)
        c.ask()
        c.sync(1, stage_cnt=12, high_score=835000)
        c.sync(1, stage_cnt=10, high_score=955000, seconds=190 * 86400)
        with parity.interrupted_history(w):
            c.ask()
            active = dict(c.sql('SELECT kind,chart FROM growth_memory'))
            self.assertTrue({'long', 'reunion'} <= active.keys())
            numbers = c.sql('SELECT number,memory_key,recorded_at FROM personal_memory ORDER BY number')
        c.ask()
        c.ask()
        active = dict(c.sql('SELECT kind,chart FROM growth_memory'))
        self.assertTrue({'long-pending', 'reunion-pending'} <= active.keys())
        self.assertTrue({'long', 'reunion', 'goal', 'gold'}.isdisjoint(active))
        self.assertEqual(numbers, c.sql('SELECT number,memory_key,recorded_at FROM personal_memory ORDER BY number'))
        self.assertFalse(c.sql("SELECT number FROM personal_memory WHERE detail LIKE '%\"months\"%'"))
        parity.audit.ProgressAudit.assert_history(c)

    def test_when_no_attempt_belongs_to_the_new_grant_the_saved_card_does_not_invent_one(self):
        c, w = parity.FinalParity.opened(self, rows=2)
        c.sync(1, 2, stage_cnt=12, high_score=835000)
        c.sync(1, 2, stage_cnt=8, high_score=850000)
        with parity.interrupted_history(w):
            c.ask()
            w.fx.actor = 'qq_official:new_album_grant'
            w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
            c.ask()
            w.fx.offer([score(1)])
            w.deliver()
            c.ask()
            c.sync(1, 2, stage_cnt=9, high_score=959000, seconds=WEEK)
            c.ask()
            self.assertIn('959,000', c.ask('makina 收藏回忆 1'))
            keys = 'SELECT memory_key,number,favorite_at FROM personal_memory ORDER BY number'
            cards = c.sql(keys)
        c.ask()
        self.assertEqual(c.sql(keys), cards)
        for number, in c.sql('SELECT number FROM personal_memory'):
            page = c.ask(f'makina 回忆卡 {number}')
            self.assertIn('游玩次数有过重置', page)
            self.assertNotRegex(page, '959,000|记下一次练习|一起练习|金合格|个人最佳|达成')
        self.assertFalse(c.sql("SELECT 1 FROM growth_memory WHERE kind IN ('practice','score','goal','gold')"))
        parity.audit.ProgressAudit.assert_history(c)

    def test_the_fourth_week_moves_with_the_evidence_not_the_bookmark(self):
        c, w = self.signed()
        for i in range(3):
            c.sync(1, seconds=WEEK if i else 300)
            c.ask()
        c.sync(1, stage_cnt=15)
        c.sync(1, stage_cnt=12, seconds=WEEK)
        saved = "SELECT number,favorite_at,recorded_at FROM personal_memory WHERE kind='song'"
        with parity.interrupted_history(w):
            c.ask()
            self.assertIn('至少 4 周', c.ask('makina 收藏回忆 2'))
            original, = c.sql(saved)
        self.assertIn('至少 3 周', c.ask('makina 回忆卡 2'))
        self.assertEqual(c.sql("SELECT kind FROM growth_memory WHERE kind LIKE 'familiar%'"), [('familiar-pending',)])
        c.sync(1, stage_cnt=15)
        c.ask()
        c.sync(1, seconds=WEEK)
        self.assertIn('至少 4 周', c.ask('makina 回忆卡 2'))
        self.assertEqual(c.sql(saved), [original])
        self.assertEqual(c.sql("SELECT kind FROM growth_memory WHERE kind LIKE 'familiar%'"), [('familiar',)])
        parity.audit.ProgressAudit.assert_history(c)
