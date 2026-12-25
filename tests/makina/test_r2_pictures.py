"""Generate all review material from live synthetic commands, with a matching text fallback."""
import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from experience_r2 import DAY, Room, save
from taiko_bot.makina.presentation.canvas import Canvas, WIDTH
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.reward_weeks import WEEK


class R2Pictures(unittest.TestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        return Room(temp.name, **options)

    def sample(self, slug, room, text='makina'):
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'r2-samples'
        captured = []
        original = Canvas.render

        def capture(canvas, height, *args, **kwargs):
            captured.append(canvas)
            return original(canvas, height, *args, **kwargs)

        async def receive(reply, verify):
            with patch.object(Canvas, 'render', capture):
                save(reply, directory, slug)
            verify()

        reply = asyncio.run(room.reply(text, receive=receive))
        self.assertIsNotNone(reply.card)
        check_visible(reply.text, reply.controls)
        with Image.open(directory / (slug + '.png')) as im:
            self.assertEqual(im.width, WIDTH)
            self.assertLess(im.height, 3800)
            self.assertEqual(im.format, 'PNG')
            im.verify()
        self.geometry(slug, captured[0])
        transcript = (directory / (slug + '.txt')).read_text()
        self.assertIn(reply.text, transcript)
        for _, command in reply.controls:
            self.assertIn(command, transcript)
        return reply

    def geometry(self, slug, canvas):
        self.assertEqual(canvas.strings[0], 'MY MAKINA')
        check_visible('\n'.join(canvas.strings))
        boxes = []
        for op in canvas.ops:
            if op[0] != 'text':
                continue
            _, x, y, text, size, weight, _, anchor = op
            width = canvas.measure(text, size, weight)
            start = x-width if anchor == 'r' else x
            self.assertGreaterEqual(start, 20, (slug, text))
            self.assertLessEqual(start+width, WIDTH-20, (slug, text))
            self.assertNotIn(text.strip(), ('。', '！', '？', '，', '、', '分'), (slug, text))
            self.assertFalse(text.lstrip().startswith(('，', '。', '、', '？', '！')), (slug, text))
            if slug in ('37-specialist', '38-crown') and text.startswith('金合格 · '):
                self.assertRegex(text, r'达成 \+\d+，金合格 \+\d+$', slug)
            if not text.strip():
                continue
            for a, b, mid, scale, other in boxes:
                # Visible text boxes may not collide. Exclude tiny stroke overhang.
                if abs(y-mid) < .42*(size+scale):
                    self.assertLess(min(b, start+width)-max(a, start), 2, (slug, other, text))
            boxes.append((start, start+width, y, size, text))

    def test_first_six(self):
        self.sample('01-new', self.room(empty=True))
        self.sample('02-legacy', self.room(delivered=False))
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.practice(10, high_score=898900)
        self.sample('03-pb100', w)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.practice(2, high_score=904000)
        asyncio.run(w.reply('makina 结算'))
        w.practice(16)
        asyncio.run(w.reply('makina 结算'))
        reply = self.sample('04-last-level', w)
        self.assertIn('三档齐鸣 2/3', reply.text)
        self.assertIn('金色三重奏 0/3', reply.text)
        w = self.room(spare=True)
        asyncio.run(w.reply('makina'))
        w.practice(1, 2, 3, 4, 5, 6, 7, 8, 12, 14, 16, 18)
        self.assertIn('目标奖励还可得', self.sample('05-full', w).text)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.now += 35*DAY
        self.assertIn('35 天', self.sample('06-return', w).text)

    def test_two_gold_playthrough(self):
        w = self.room()
        asyncio.run(w.two_gold())
        self.sample('07-two-gold', w)
        self.sample('08-eligible', w, 'makina 适用目标')
        w.practice(10, high_score=900000)
        self.sample('09-ordinary', w, 'makina 结算')
        w.practice(10, high_score=940000)
        self.sample('10-gold', w, 'makina 结算')
        self.sample('11-next', w)
        self.sample('12-experiences', w, 'makina 共同经历')
        self.sample('13-week', w, 'makina 周计划')

    def test_task_conditions_agree_with_eligible_goals(self):
        w = self.room()
        asyncio.run(w.two_gold())
        second = self.sample('37-specialist', w, 'makina 任务 2')
        self.assertIn('金雅以上，且达到 970,000 分', second.text)
        self.assertIn('刷新最佳；第一次打这张谱，要拿到金雅以上', second.text)
        third = self.sample('38-crown', w, 'makina 任务 3')
        self.assertIn('通关并取得金雅以上，或全良', third.text)
        self.assertIn('全连并取得紫雅以上，或全良', third.text)

    def test_chat(self):
        w = self.room()
        self.sample('14-chat', w, 'makina 聊聊')
        self.sample('15-warm', w, 'makina 聊聊 热身')
        self.sample('16-rest', w, 'makina 聊聊 休息')
        w.practice(8, full_combo_cnt=1, crown='gold')
        self.sample('17-remember', w, 'makina 聊聊 回忆')

    def test_late_long_and_missing(self):
        w = self.room(name='星明かりの海 /《鼓点》♪ [CQ:at,qq=123] ' + 'KAZE'*35 + ' 终章')
        asyncio.run(w.reply('makina'))
        w.practice(10, high_score=898900)
        w.fx.publish(dict(w.fx.current, profile=dict(mydon_name='和真希奈一起看星星的鼓手'*3)))
        reply = self.sample('18-long-name', w)
        self.assertIn('41,100 分', reply.text)
        self.assertNotIn('[CQ:', reply.text)
        self.assertNotIn('qq=123', reply.text)
        self.assertEqual(reply.text.count('星明かりの海'), 1)
        self.assertEqual(len(reply.player), 32)
        w = self.room()
        asyncio.run(w.reply('makina'))
        for row in w.rows:
            row.pop('best_score_rank')
        w.now += 1000
        w.publish(w.now-5)
        self.assertNotIn('当前最佳', self.sample('19-uncertain', w).text)
        w = self.room()
        asyncio.run(w.reply('makina'))
        played = w.now+30
        w.now += WEEK
        w.practice(10, when=played, high_score=940000)
        self.sample('20-delayed', w, 'makina 结算')
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.now += 38*DAY
        w.practice(8, full_combo_cnt=1, crown='gold')
        self.sample('21-long-goal', w)
        w = self.room(spare=True)
        asyncio.run(w.reply('makina'))
        w.play()
        self.sample('22-capped', w)
        self.sample('23-concurrent', w, 'makina 共同经历')
        w = self.room(source='hiroba')
        asyncio.run(w.reply('makina'))
        w.now += 3600
        w.publish(w.now-5)
        asyncio.run(w.reply('makina'))
        w.practice(10, high_score=940000, best_score_rank=5)
        reply = self.sample('24-hiroba', w, 'makina 结算')
        self.assertIn('这段时间', reply.text)
        self.assertIn('更新hiroba', reply.text)
        self.assertNotIn('taikoupdate', reply.text)
        self.assertEqual(reply.screen.companion.update, '更新hiroba')

    def test_navigation_repeats_and_empty_states(self):
        w = self.room()
        asyncio.run(w.reply('makina'))
        self.assertIn('1,200 分', self.sample('25-near', w).text)
        w = self.room(spare=True)
        asyncio.run(w.reply('makina'))
        w.practice(2)
        asyncio.run(w.reply('makina'))
        w.now += WEEK
        w.play()
        self.assertIn('周加成已拿齐', self.sample('26-all-bonus', w).text)
        w = self.room()
        asyncio.run(w.two_gold())
        self.assertIn('上一页', self.sample('27-page-two', w, 'makina 适用目标 2').text)
        w = self.room(delivered=False)
        self.sample('28-no-goals', w, 'makina 适用目标')
        self.sample('29-no-memories', w, 'makina 共同经历')
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.practice(10, high_score=898900)
        asyncio.run(w.reply('makina'))
        w.practice(10, high_score=899400)
        self.assertIn('一次次靠近', self.sample('30-closer', w, 'makina 共同经历').text)

    def test_retries_elapsed_time_and_existing_bond_level(self):
        w = self.room()
        asyncio.run(w.two_gold())
        w.practice(10, high_score=940000)
        async def timeout(reply, verify):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            asyncio.run(w.reply('makina 结算', receive=timeout))
        self.assertIn('这次练习已经记下了', self.sample('31-retry', w, 'makina 结算').text)
        self.assertIn('新的游玩记录', self.sample('32-unchanged', w, 'makina 结算').text)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.now += 3600
        w.publish(w.now - 5)
        asyncio.run(w.reply('makina'))
        w.now += 2 * DAY
        w.practice(10, high_score=899900, stage_cnt=11)
        period = self.sample('33-interval', w, 'makina 结算').text
        self.assertIn('1 条游玩记录', period)
        self.assertNotIn('1 次游玩', period)
        self.assertIn('这段时间 · 2026.12.22 至 2026.12.24', period)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.practice(19, high_score=955000, best_score_rank=5, full_combo_cnt=1, crown='gold')
        self.assertIn('第一次就打出了金雅以上', self.sample('34-debut', w).text)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.now += 365 * DAY
        self.assertIn('1 周年', self.sample('35-anniversary', w).text)
        w = self.room()
        asyncio.run(w.reply('makina'))
        w.play()
        asyncio.run(w.reply('makina'))
        w.now += WEEK
        w.play()
        self.assertEqual(asyncio.run(w.reply('makina')).screen.profile.bond, 4)
        w.now += 9 * DAY
        change = self.sample('36-bond', w)
        self.assertEqual(change.screen.profile.bond, 5)
        self.assertIn('羁绊到 2 级', change.text)
        self.assertNotIn('羁绊到 2 级', asyncio.run(w.reply('makina')).text)
