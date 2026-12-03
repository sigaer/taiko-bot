"""Unit checks for contextual QQ payloads; no Bot instance or simulated conversation."""
import asyncio
from types import SimpleNamespace
import unittest

from taiko_bot.makina.presentation.controls import HOME, controls_for
from taiko_bot.makina.presentation import copy
from taiko_bot.makina.presentation.models import (
    ChartDisplay, PracticeDisplay, ScreenDisplay, ProfileDisplay, WeekDisplay, NoticeDisplay,
)
from taiko_bot.runtime.player.makina_keyboard import build_keyboard
from taiko_bot.runtime.player.center.messages import send_text_reply


class ControlsTests(unittest.TestCase):
    def test_task_navigation_and_every_button_use_makina_prefix(self):
        from dataclasses import replace
        from taiko_bot.makina.qq import parse
        self.assertIn(('查看本周练习', 'makina 任务'), HOME)
        self.assertIn(('查看本周委托', 'makina 委托'), HOME)
        state = ScreenDisplay('home', 1, 1, ProfileDisplay(1, 0, 0, 80, 0, 1, 0, 0, 5),
            WeekDisplay('11-30', '12-06', 0, 0, 5, '本周进行中'),
            tuple(PracticeDisplay(i, copy.TRACKS['replay'], copy.STATUS['offered'], ChartDisplay(),
                '再游玩一次', '游玩一次后更新成绩', False, 2) for i in range(1, 20)), (), (), 0, 0, NoticeDisplay())
        for page in ('home', 'week', 'practices', 'commissions', 'detail', 'accept', 'abandon', 'settle', 'rewards', 'history'):
            for index in (1, 2, 3):
                controls = controls_for(replace(state, page=page, page_index=index))
                self.assertLessEqual(len(controls), 10)
                for _, command in controls:
                    self.assertTrue(command == 'makina' or command.startswith('makina '))
                    self.assertNotEqual(parse(command).page_name, '用法')
        self.assertIn(('查看本周练习', 'makina 任务'), controls_for(replace(state, page='detail')))
        self.assertNotIn('「真希奈 ', copy.HELP)
        self.assertNotIn('我的Makina', copy.HELP)
        for command in ('makina', 'makina 成长', 'makina 羁绊', 'makina 周计划', 'makina 任务 2',
                        'makina 委托', 'makina 详情 16', 'makina 接受 16', 'makina 放弃 16',
                        'makina 结算', 'makina 奖励', 'makina 历史', 'makina 帮助'):
            self.assertNotEqual(parse(command).page_name, '用法')

    def test_button_caption_and_unsupported_client_copy_are_guarded(self):
        from taiko_bot.makina.presentation.safety import UnsafeCopy
        for controls in ((('actionId', 'makina'),), (('查看练习详情', 'makina 详情 chartId'),)):
            with self.assertRaises(UnsafeCopy):
                build_keyboard(controls)

    def test_contextual_pages_and_acceptance_use_only_normal_commands(self):
        from dataclasses import replace
        state = ScreenDisplay('practices', 1, 1, ProfileDisplay(1, 0, 0, 80, 0, 1, 0, 0, 5),
            WeekDisplay('11-30', '12-06', 0, 0, 5, '本周进行中'),
            tuple(PracticeDisplay(i, copy.TRACKS['replay'], copy.STATUS['offered'], ChartDisplay(),
                '再游玩一次', '游玩一次后更新成绩', False, 2) for i in range(1, 14)), (), (), 0, 0, NoticeDisplay())
        controls = controls_for(state)
        self.assertIn(('查看练习详情 1', 'makina 详情 1'), controls)
        self.assertIn(('更多练习详情', 'makina 选择练习 2'), controls)
        self.assertLessEqual(len(controls), 10)
        state = replace(state, page='detail')
        details = controls_for(state)
        self.assertNotIn('makina 接受 1', [command for _, command in details])
        self.assertIn(('核验进度', 'makina 结算'), details)
        self.assertIn(('放弃练习', 'makina 放弃 1'), details)
        self.assertIn(('替换练习', 'makina 替换 1'), details)
        state = replace(state, practices=(replace(state.practices[0], status=copy.STATUS['accepted']),))
        kept = controls_for(state)
        self.assertIn(('核验进度', 'makina 结算'), kept)
        self.assertNotIn(('替换练习', 'makina 替换 1'), kept)

    def test_keyboard_and_markdown_are_one_reply_without_a_second_send(self):
        captured = []
        class Transport:
            async def send(self, event, message):
                captured.append(message)
        event = SimpleNamespace(group_openid='unit-group', id='unit-message')
        keyboard = build_keyboard(HOME)
        asyncio.run(send_text_reply(Transport(), event, '真希奈 · 测试', keyboard=keyboard))
        self.assertEqual(len(captured), 1)
        self.assertTrue(captured[0]['markdown'])
        self.assertTrue(captured[0]['keyboard'])
        buttons = [button for row in keyboard.content.rows for button in row.buttons]
        self.assertTrue(all(button.action.enter and button.action.type == 2 for button in buttons))
        self.assertEqual([button.action.data for button in buttons], [command for _, command in HOME])
