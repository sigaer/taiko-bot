"""Unit checks for contextual QQ payloads; no Bot instance or simulated conversation."""
import asyncio
from types import SimpleNamespace
import unittest

from taiko_bot.makina.controls import HOME, controls_for
from taiko_bot.makina.qq import Command
from taiko_bot.runtime.player.makina_keyboard import build_keyboard
from taiko_bot.runtime.player.center.messages import send_text_reply


class ControlsTests(unittest.TestCase):
    def test_contextual_pages_and_acceptance_use_only_normal_commands(self):
        state = {'missions': [dict(id=i, status='offered', spec={'category': 'replay'}) for i in range(1, 14)]}
        controls = controls_for(Command('任务'), state)
        self.assertIn(('详情 #1', '真希奈 详情 1'), controls)
        self.assertIn(('下一页', '真希奈 任务 2'), controls)
        self.assertLessEqual(len(controls), 10)
        details = controls_for(Command('详情', number=1), state)
        self.assertIn(('接受 #1', '真希奈 接受 1'), details)
        state['missions'][0]['status'] = 'accepted'
        self.assertNotIn(('接受 #1', '真希奈 接受 1'), controls_for(Command('详情', number=1), state))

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
