"""The unified Bot surface and unchanged V1 command boundary."""
from io import BytesIO
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from taiko_application.commands import CommandContext
from taiko_application.commands.recommendation import RecommendationRequest, prepare_recommendation
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import parse_request, project, render_image
from taiko_bot.portfolio import sheet_image
from taiko_bot.runtime.player.center.recommendation_support.aliases import DIM_MAP

ALIASES = 'taikorec|推荐歌曲|歌曲推荐'


def batch():
    labels = {'flag': ('粉雅，当前 900000 分', '取得紫雅'),
              'pb': ('当前 PB 900,000', '稳定达到 910,000 分'),
              'specialist': ('当前 PB 900,000', '练习复合 · 突破'), 'crown': ('已通关', '全连 FC')}
    return dict(displayActions=[
        dict(module=m, chart_id=f'{m}-{i}', actionId=f'{m}/{i}', title=f'测试谱 {m}-{i}',
             course=4, stars=9, currentScore=900000, target=910000, status=status, goal=goal,
             reason='private reason', evidence={'private': True})
        for m, (status, goal) in labels.items() for i in range(4)])


class PresentationTests(unittest.TestCase):
    def test_controls_route_only_complete_grammar(self):
        for text, output in [('推荐歌曲', 'query'), ('歌曲推荐', 'query'),
                             ('TaIkOrEc 换一批', 'rotate'), ('推荐歌曲 刷新', 'query')]:
            self.assertEqual(parse_request(text, ALIASES), output)
        for tail in ('PB', 'FLAG', '专项', '皇冠', '第0页', '第2页', '试点 help', '反馈 ok', '紫雅 9星'):
            self.assertIsNone(parse_request('推荐歌曲 ' + tail, ALIASES))

    def test_existing_dimension_parser_and_limits(self):
        ports = SimpleNamespace(DIM_MAP=DIM_MAP,
                                TAIKOREC_COMMAND_EXTRACT_RE=re.compile(rf'^(?:{ALIASES})\s*(.*)$', re.I),
                                parse_target_recommendation_request=lambda tail: (None, None, None))
        for dim in ('综合', '精度力', '大歌力', '体力', '高速处理', '节奏处理', '复合处理'):
            for suffix in (' 12', '12'):
                text = '推荐歌曲 ' + dim + suffix
                self.assertIsNone(parse_request(text, ALIASES))
                self.assertEqual(prepare_recommendation(CommandContext(text=text, profile='center'), ports),
                                 RecommendationRequest(basis=DIM_MAP[dim], dimension=dim, limit=12))

    def test_compact_grid_labels_and_receipt_follow_the_same_cards(self):
        b = batch()
        pb = next(a for a in b['displayActions'] if a['module'] == 'pb')
        pb['challenge'] = 920000
        specialist = [a for a in b['displayActions'] if a['module'] == 'specialist']
        for action, goal in zip(specialist, ('复合 · 突破', '手速 · 挑战', '爆发 · 进阶', '精度 · 巩固')):
            action['goal'] = f'练习{goal}'
        sheet = project(b)
        self.assertEqual([section.module for section in sheet.sections], list(QUOTAS))
        self.assertCountEqual(sheet.action_ids, [a['actionId'] for a in b['displayActions']])
        self.assertNotIn('private', repr(sheet))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            png = render_image(sheet)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual((image.format, image.n_frames), ('PNG', 1))
            self.assertEqual(image.size, (800, 1056))
            for call in draw.call_args_list:
                surface, (x, y), text, font, *_ = call.args
                self.assertGreaterEqual(x, 0)
                self.assertLessEqual(x + sheet_image._width(text, font), surface._image.width)
                self.assertLessEqual(surface.textbbox((x, y), text, font=font)[3], surface._image.height)
        positions = {c.args[2]: c.args[1] for c in draw.call_args_list}
        for module, label in sheet_image.MODULE_LABELS.items():
            rim, face = (c for c in draw.call_args_list if c.args[2] == label)
            self.assertEqual(rim.kwargs['stroke_fill'], sheet_image.WHITE)
            self.assertEqual(face.kwargs['stroke_fill'], sheet_image.BLACK)
            self.assertGreater(rim.kwargs['stroke_width'], face.kwargs['stroke_width'])
            self.assertEqual(face.args[4], sheet_image.MODULE_COLORS[module])
        self.assertEqual(len(set(sheet_image.MODULE_COLORS.values())), 4)
        for i, section in enumerate(sheet.sections):
            for card in section.cards:
                x, y = positions[card.title]
                self.assertEqual(x > image.width / 2, i % 2 == 1)
                self.assertEqual(y >= positions['专项'][1], i >= 2)
        for label in ('刷分', '900,000 → 稳定 910,000', '差 10,000 · 可选挑战 920,000', '粉雅 → 紫雅',
                      '分数线 910,000 · 差 10,000', '复合 · 进阶', '手速 · 挑战', '爆发 · 进阶', '精度 · 巩固',
                      '已通关 → 全连 FC'):
            self.assertIn(label, positions)
        self.assertEqual(sum('可选挑战' in c.args[2] for c in draw.call_args_list), 1)
        for label in ('16 首', '4 首', 'PB', '候选不足'):
            self.assertNotIn(label, ' '.join(positions))
        heading, = (c for c in draw.call_args_list if c.args[2] == '推荐歌曲')
        self.assertAlmostEqual(heading.args[1][0] + sheet_image._width('推荐歌曲', heading.args[3]) / 2,
                               image.width / 2)

    def test_long_titles_remain_in_public_data_and_fit_the_panel(self):
        title = 'LongSongName' * 13 + '★特別版'
        item = batch()['displayActions'][0]
        item['title'] = title
        sheet = project(dict(displayActions=[item]))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            render_image(sheet)
        self.assertEqual(sheet.sections[1].cards[0].title, title)
        clipped, = (c for c in draw.call_args_list if c.args[2].endswith('…'))
        badge, = (c for c in draw.call_args_list if c.args[2] == '鬼★9')
        surface, (title_x, _), text, font, _ = clipped.args
        self.assertEqual(font.size, 22)
        box = sheet_image.text_bbox(surface, text, font)
        badge_box = sheet_image.text_bbox(surface, badge.args[2], badge.args[3])
        self.assertLessEqual(title_x + box[2] + 8, badge.args[1][0] + badge_box[0])
        self.assertEqual(badge.args[1][0] + badge_box[2], sheet_image.WIDTH - sheet_image.SIDE - sheet_image.PAD)
        self.assertEqual(sheet.action_ids, (item['actionId'],))
        self.assertTrue(any(c.args[2] == '候选不足' for c in draw.call_args_list))

    def test_long_title_that_fits_at_22_is_shown_in_full(self):
        title = '精度练习 - Special Edition'
        draw = ImageDraw.Draw(Image.new('RGB', (800, 64)))
        width = sheet_image.text_bbox(draw, title, sheet_image._font(22, True))[2]
        shown, font = sheet_image._fit_title(draw, title, width)
        self.assertEqual((shown, font.size), (title, 22))


if __name__ == '__main__':
    unittest.main()
