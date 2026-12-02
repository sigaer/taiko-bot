"""Unit checks for contextual QQ payloads; no Bot instance or simulated conversation."""
import asyncio
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from taiko_bot.makina.controls import HOME, controls_for
from taiko_bot.makina.qq import Command
from taiko_bot.runtime.player.makina_keyboard import build_keyboard
from taiko_bot.runtime.player.center.messages import send_text_reply


class ControlsTests(unittest.TestCase):
    def test_recommendation_status_is_read_only_and_owner_scoped(self):
        from taiko_bot.makina.engine import week_start
        from taiko_bot.makina.recommendation_status import summary
        from time import time
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            path = Path(root) / 'growth.sqlite3'
            with sqlite3.connect(path) as conn:
                conn.execute('CREATE TABLE mission(player TEXT,week INTEGER,spec TEXT,status TEXT)')
                conn.executemany('INSERT INTO mission VALUES(?,?,?,?)', [
                    (owner, week_start(int(time())), '{"action":{"actionId":"a1"}}', status)
                    for owner, status in [('owner', 'accepted'), ('other', 'completed')]])
            before = path.read_bytes()
            self.assertIn('进行中 1 项，已完成 0 项', summary(root, 'owner', ('a1',)))
            self.assertIn('进行中 0 项，已完成 1 项', summary(root, 'other', ('a1',)))
            self.assertEqual(path.read_bytes(), before)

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
