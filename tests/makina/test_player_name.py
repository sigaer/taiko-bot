"""Makina pictures name their player, so pictures from several players in one chat can be told apart."""
from dataclasses import replace
import os
import tempfile
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.makina.display_projection import NAME_LIMIT, player_name
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import _prepare
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.presentation.image import available_font, render_text_image


class PlayerNameTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.world = World(scratch.name)
        self.font = available_font('/unused')

    def named(self, name):
        w = self.world
        publish = w.fx.publish
        w.fx.publish = lambda payload, *args, **kw: publish(
            dict(payload, profile=dict(gameCostume=dict(mydon_name=name))), *args, **kw)
        w.publish(w.now - 20)

    def reply(self, text):
        w = self.world
        with w.fx.reader.grant(w.fx.actor) as grant:
            return _prepare(w.engine, grant, parse(text), w.now).reply

    def drawn(self, reply):
        strings, original = [], Canvas.render
        def capture(canvas, *args, **kwargs):
            strings.extend(canvas.strings)
            return original(canvas, *args, **kwargs)
        with patch.object(Canvas, 'render', capture):
            data = render_text_image(reply, self.font).getvalue()
        return strings, data

    def test_name_rules(self):
        self.assertEqual(player_name(dict(profile=dict(gameCostume=dict(mydon_name='鼓手 A')))), '鼓手 A')
        self.assertEqual(player_name(dict(profile=dict(mydon_name='鼓手B'))), '鼓手B')
        self.assertEqual(player_name(dict(profile=dict(mydon_name='a\nb\x00c'))), 'a b c')
        self.assertEqual(len(player_name(dict(profile=dict(mydon_name='鼓' * 80)))), NAME_LIMIT)
        for current in (None, {}, dict(profile=None), dict(profile=dict(mydon_name=7)), dict(profile=dict())):
            self.assertEqual(player_name(current), '')
        # A name the visible-copy guard would refuse is left off rather than failing the picture.
        self.assertEqual(player_name(dict(profile=dict(mydon_name='Unknown'))), '')

    def test_every_picture_names_its_player(self):
        self.named('鼓手 A')
        for command in ('我的Makina', 'makina 任务', 'makina 成长', 'makina 商店', 'makina 商品 1',
                        'makina 状态', 'makina 结算', 'makina 奖励', 'makina 履历',
                        'makina 共同成长', 'makina 回忆', 'makina 成就'):
            reply = self.reply(command)
            self.assertEqual(reply.player, '鼓手 A', command)
            self.assertNotIn('鼓手 A', reply.text, command)  # the picture only; the text reply is unchanged
            strings, _ = self.drawn(reply)
            self.assertIn('鼓手 A', strings, command)

    def test_a_long_name_is_cut_to_its_line(self):
        self.named('鼓' * 30)
        for command in ('我的Makina', 'makina 商店', 'makina 商品 1'):
            strings, _ = self.drawn(self.reply(command))
            name = next(s for s in strings if s.startswith('鼓'))
            self.assertTrue(name.endswith('…'), command)

    def test_no_name_leaves_the_picture_as_before(self):
        reply = self.reply('我的Makina')
        self.assertEqual(reply.player, '')
        strings, data = self.drawn(reply)
        self.assertEqual(strings[0], 'MY MAKINA')
        self.assertNotEqual(data, render_text_image(replace(reply, player='鼓手 A'), self.font).getvalue())


if __name__ == '__main__':
    unittest.main()
