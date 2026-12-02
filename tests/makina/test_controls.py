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
    def test_button_caption_and_unsupported_client_copy_are_guarded(self):
        from taiko_bot.makina.presentation.safety import UnsafeCopy
        for controls in ((('actionId', '我的Makina'),), (('查看练习详情', '真希奈 详情 chartId'),)):
            with self.assertRaises(UnsafeCopy):
                build_keyboard(controls)

    def test_contextual_pages_and_acceptance_use_only_normal_commands(self):
        from dataclasses import replace
        state = ScreenDisplay('practices', 1, 1, ProfileDisplay(1, 0, 0, 80, 0, 1, 0, 0, 5),
            WeekDisplay('11-30', '12-06', 0, 0, 5, '本周进行中'),
            tuple(PracticeDisplay(i, copy.TRACKS['replay'], copy.STATUS['offered'], ChartDisplay(),
                '再游玩一次', '游玩一次后更新成绩', False, 2) for i in range(1, 14)), (), (), 0, 0, NoticeDisplay())
        controls = controls_for(state)
        self.assertIn(('查看练习详情 1', '真希奈 详情 1'), controls)
        self.assertIn(('下一页', '真希奈 任务 2'), controls)
        self.assertLessEqual(len(controls), 10)
        state = replace(state, page='detail')
        details = controls_for(state)
        self.assertIn(('接受练习', '真希奈 接受 1'), details)
        self.assertIn(('放弃练习', '真希奈 放弃 1'), details)
        state = replace(state, practices=(replace(state.practices[0], status=copy.STATUS['accepted']),))
        self.assertNotIn(('接受练习', '真希奈 接受 1'), controls_for(state))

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
