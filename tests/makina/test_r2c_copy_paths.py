"""Player-facing facts and buttons before a first play, without a PB and after a late proof."""
from datetime import datetime
import os
import tempfile
import unittest

from experience_r2c_world import Studio
from test_r2c_final_parity import interrupted_history
from taiko_bot.makina.presentation import journal
from taiko_bot.makina.presentation.canvas import Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import SHANGHAI


class PracticeCopy(unittest.IsolatedAsyncioTestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        return Studio(temp.name, '小河', **options)

    async def test_first_home_can_already_report_an_outing_after_an_earlier_receipt(self):
        w = self.room(known=0)
        help_page = await w.say('makina 帮助')
        w.sheet()
        w.play((22,), score=690000)
        first = await w.say('makina')
        self.assertIn('自主练习 · 初次游玩', first.text)
        self.assertIn('Lighthouse 07', first.text)
        self.assertEqual(w.totals()['slots'], 1)
        self.assertIn('已有起点', help_page.text)
        self.assertIn('首次打开', help_page.text)
        recent = await w.say(dict(help_page.controls)['自主练习'])
        self.assertIn('Lighthouse 07', recent.text)
        self.assertEqual(w.totals()['plays'], 1)

    async def test_no_pb_is_real_history_even_with_an_empty_recommendation_archive(self):
        w = self.room(known=140, veteran=True)
        await w.say('makina')
        self.assertEqual(w.totals()['plays'], 0)
        for _ in range(2):
            w.play((8,))  # This chart already had a perfect crown and its maximum score.
            settled = await w.say('makina 结算')
            self.assertNotRegex(settled.text, r'个人最佳 [\d,]+ →|个人最佳提高了')
            self.assertNotIn('获得全良', settled.text)
        self.assertEqual(w.totals()['slots'], 1)
        w.day(8)
        archive = await w.say('makina 历史练习')
        self.assertIn('换下来的推荐目标', archive.text)
        self.assertNotIn('还没有历史练习', archive.text)
        compact = await w.say(dict(archive.controls)['共同经历'])
        self.assertEqual(compact.text.count('今夜开到海边'), 1)
        self.assertIn('自主练习 · 本页 2 条记录', compact.text)
        moments = await w.say(dict(compact.controls)['查看明细'])
        self.assertEqual(moments.text.count('今夜开到海边'), 2)
        self.assertEqual(len({panel.label for panel in moments.card.panels}), 2)
        self.assertEqual((await w.say(dict(moments.controls)['返回概览'])).text, compact.text)
        own = await w.say(dict(archive.controls)['自主练习'])
        self.assertIn('多次练过这张谱', own.text)
        included = await w.say(dict(own.controls)['加入第 1 首'])
        self.assertIn('今夜开到海边', included.text)
        for page in ('周计划', '成长', '结算'):
            buttons = dict((await w.say('makina ' + page)).controls)
            self.assertEqual(buttons['当前推荐'], 'makina 任务')
        current = await w.say(buttons['当前推荐'])
        self.assertIn('还没有推荐目标', current.text)
        self.assertIn(('自主练习', 'makina 自主练习'), current.controls)
        self.assertEqual(w.totals()['targets'], 0)
        w.play((9,), score=940000, combo=True)
        await w.say('makina 结算')
        for _ in range(2):
            w.play((9,))
            await w.say('makina 结算')
        page = await w.say('makina 共同经历')
        self.assertEqual(len(page.card.panels), 2)
        self.assertIn('本页 2 条记录', page.card.panels[0].label)
        self.assertIn('获得全连皇冠', page.card.panels[1].body)
        self.assertIn('820,000 → 940,000 分', page.card.panels[1].body)
        previous = await w.say(dict(page.controls)['下一页'])
        self.assertIn('第 2/2 页', previous.text)
        old = await w.say(dict(previous.controls)['查看明细'])
        self.assertEqual(old.card.panels, moments.card.panels)
        self.assertEqual(dict(old.controls)['上一页'], 'makina 共同经历 明细 1')

    async def test_restored_weekly_bonus_uses_the_original_week_and_the_actual_posting_day(self):
        w = self.room()
        await w.say('makina')
        w.play((13,), score=840000)
        w.play((14,))
        with interrupted_history(w):
            await w.say('makina 结算')
            self.assertEqual(w.totals()['plays'], 0)
            w.day(9)
            w.play((15,))
            await w.say('makina 结算')
            self.assertEqual(w.totals()['plays'], 1)
        w.publish(w.now)
        posted = await w.say('makina 结算')
        self.assertIn('含补记', posted.text)
        self.assertEqual(w.totals()['plays'], 3)
        self.assertEqual(w.totals()['slots'], 1)
        history = await w.say('makina 历史')
        original = datetime.fromtimestamp(ANCHOR, SHANGHAI).strftime('%Y.%m.%d')
        posting_day = datetime.fromtimestamp(w.now, SHANGHAI).strftime('%m-%d')
        canvas = Canvas(Fonts(available_font('/unused')))
        journal.history(canvas, history.screen)
        for visible in (history.text, '\n'.join(canvas.strings)):
            self.assertIn('按入账日', visible)
            self.assertIn(original + ' 当周加成 · 开场鼓点', visible)
            self.assertIn('本周加成 · 连周同行', visible)
            self.assertNotIn('本周加成 · 开场鼓点', visible)
        self.assertEqual({row.date for row in history.screen.history}, {posting_day})
        records = await w.say('makina 本周练习记录')
        self.assertIn('夜行绘卷', records.text)
        self.assertNotIn('逆风纸飞机', records.text)
        self.assertNotIn('按入账日', records.text)
        earlier = await w.say('makina 共同经历')
        self.assertIn(original, earlier.text)
        self.assertIn('后来补上的记录', earlier.text)
