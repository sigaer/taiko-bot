"""Inspect actual PNG drawing calls, fallback replies and immutable reward-independent DTOs."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from taiko_bot.portfolio import presentation, sheet_image
from tests.recommendation_pilot.test_presentation_r21 import batch

BANNED = ('样本不足', '候选不足', '数据不足', '证据不足', '置信度有限', '未达到样本门槛',
          '模型无法判断', '未绑定评分数据', '本次快照无对应实绩', '获得真希奈奖励',
          '本周奖励机会', '本周额度已满', '补记的阶段奖励', '奖励已发放',
          'V1', 'V2', 'B4', 'Ready-Now', 'Cohort', '训练模型版本', '个人样本', '内部证据')


def assert_clean(test, strings):
    for value in strings:
        for token in BANNED:
            test.assertNotIn(token, value)


class OwnerDisplayBoundary(TestCase):
    def test_current_empty_held_complete_and_recap_drawn_strings(self):
        # Use the same public font as the isolated Makina renderer. No live mounts.
        root = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("QA_RUN_TMPDIR"))))
        fonts = root / "assets/fonts"
        fonts.mkdir(parents=True)
        for name in ("FZPW_GBK.ttf", "DDFont.ttf"):
            (fonts / name).symlink_to("/usr/share/fonts/SourceHanSansCN-Medium.otf")
        self.enterContext(patch.object(sheet_image, "ROOT", root))
        b = batch()
        for a in b['displayActions']:
            a.update(chart_id=f"song:{len(a['actionId'])}:course:4", reason='样本不足 V2 B4',
                     evidence=dict(summary='证据不足', details={}))
        facts = {a['actionId']:dict(state=('pending','played','progressed','achieved')[i % 4],
                                    current=905000 if a['module']=='pb' else 2, reward='counted')
                 for i,a in enumerate(b['displayActions'])}
        before = deepcopy((b, facts))
        held = presentation.project_held(b, facts)
        changed = {k:dict(v, reward='full', slot=12, ledger='private') for k,v in facts.items()}
        self.assertEqual(held, presentation.project_held(b, changed, paid={'private'}))
        sheets = [presentation.project_bot(b), presentation.project_bot(dict(displayActions=[])), held,
                  presentation.project_held(b, facts, settlement=True, paid={'private'}),
                  presentation.project_settlement([dict(action=a,state='achieved') for a in b['displayActions']], paid={'private'})]
        for sheet in sheets:
            with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
                self.assertTrue(presentation.render_image(sheet))
            strings = [c.args[2] for c in draw.call_args_list]
            assert_clean(self, strings)
            self.assertNotIn('rewards', asdict(sheet))
            self.assertTrue(all('reward_status' not in asdict(c) for s in sheet.sections for c in s.cards))
        self.assertEqual(before, (b, facts))

    def test_qq_and_practice_pages_images_cannot_observe_weekly_accounting(self):
        from dataclasses import replace
        from taiko_bot.makina.display_projection import project
        from taiko_bot.makina.presentation import render
        from taiko_bot.makina.presentation.canvas import Canvas
        from taiko_bot.makina.presentation.image import available_font, render_text_image
        from taiko_bot.makina.qq import Command
        from tests.makina.test_presentation import state, catalog

        font = available_font('/unused')
        for progress in ('pending','played','progressed','achieved'):
            data = state('score_growth')
            data.update(continuous=True, practice_total=1, opportunities_used=12)
            data['missions'][0].update(progress=dict(state=progress, current=900000, reward='full'))
            data['history'] = [dict(kind='play', id=1, credited_event=1, slot=12, growth=9, at=1796193055),
                               dict(kind='CompensationTier', at=1796193055)]
            data['history_total'] = 2
            before = deepcopy(data)
            for page in ('任务','长期关注','历史练习','本周练习记录','详情','同谱目标','结算','历史','偏好'):
                screen = project(Command(page, number=16), data, catalog())
                reply = render(screen)
                alternate = render(replace(screen, opportunities_used=0, opportunities_limit=99))
                self.assertEqual((reply.text, reply.caption, reply.controls, reply.card),
                                 (alternate.text, alternate.caption, alternate.controls, alternate.card))
                self.assertNotIn('weekly_reward', asdict(screen.practices[0]))
                self.assertNotIn('growth', asdict(screen.practices[0]))
                strings, original = [], Canvas.render
                def capture(canvas, *args, **kwargs):
                    strings.extend(canvas.strings)
                    return original(canvas, *args, **kwargs)
                with patch.object(Canvas, 'render', capture):
                    png = render_text_image(reply, font).getvalue()
                    self.assertTrue(png)
                    self.assertEqual(png, render_text_image(alternate, font).getvalue())
                assert_clean(self, [reply.text, reply.caption, *(label for label,_ in reply.controls), *strings])
            self.assertEqual(data, before)
