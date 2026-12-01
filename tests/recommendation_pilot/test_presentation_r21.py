"""The unified Bot surface and unchanged V1 command boundary."""
from io import BytesIO
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from taiko_application.commands import CommandContext
from taiko_application.commands.recommendation import RecommendationRequest, prepare_recommendation
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import parse_request, project, render_image
from taiko_bot.portfolio import sheet_image
from taiko_bot.runtime.player.center.recommendation_support.aliases import DIM_MAP

ALIASES = 'taikorec|推荐歌曲|歌曲推荐'


def batch():
    actions = []
    for m, quota in QUOTAS.items():
        for i in range(quota):
            cid = 'shared' if i == 1 else f'{m}-{i}'
            actions.append(dict(module=m, chart_id=cid, actionId=f'{m}/{i}', title=f'测试谱 {cid}',
                                course=4, stars=9, currentScore=900000, target=910000,
                                status='当前 PB 900,000', goal='取得金雅' if m == 'flag' else '练习目标',
                                reason='V1/V2 分歧', evidence=dict(confidence='ESS', summary='Cohort',
                                details={'internal': 'Rhythm Residual'})))
    return dict(activeActions=actions, shortfalls={k: 0 for k in QUOTAS})


class PresentationTests(unittest.TestCase):
    def test_controls_route_only_complete_grammar(self):
        for text, output in [('推荐歌曲', 'query'), ('歌曲推荐', 'query'),
                             ('TaIkOrEc 换一批', 'rotate'), ('推荐歌曲 刷新', 'refresh')]:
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

    def test_full_sheet_draws_each_chart_and_all_32_actions(self):
        b = batch()
        b['activeActions'][0]['challenge'] = 920000
        sheet = project(b)
        self.assertEqual(len(sheet.cards), 29)
        self.assertEqual(sheet.counts, dict(QUOTAS))
        shared, = [c for c in sheet.cards if c.title == '测试谱 shared']
        self.assertEqual(len(shared.goals), 4)
        self.assertCountEqual(sheet.action_ids, [a['actionId'] for a in b['activeActions']])
        self.assertEqual(len(set(sheet.action_ids)), 32)
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            png = render_image(sheet)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual((image.format, image.n_frames), ('PNG', 1))
            self.assertGreater(image.height, image.width)
            for call in draw.call_args_list:
                surface, (x, y), text, font, *_ = call.args
                self.assertGreaterEqual(x, 0)
                self.assertLessEqual(x + sheet_image._width(text, font), surface._image.width)
                self.assertLessEqual(surface.textbbox((x, y), text, font=font)[3], surface._image.height)
        drawn = [call.args[2] for call in draw.call_args_list]
        self.assertCountEqual([line for line in drawn if line.startswith('测试谱')], [c.title for c in sheet.cards])
        self.assertIn('还差 10,000 分 · 可选挑战 920,000 分', drawn)
        self.assertIn('分数线 910,000 分 · 还差 10,000 分', drawn)
        self.assertNotRegex(' '.join(drawn), r'Cohort|ESS|V1|V2|Rhythm Residual|信心|下一页')

    def test_long_titles_and_multigoal_status_wrap_without_truncation(self):
        long = 'LongSongName' * 13 + '★特別版'
        item = batch()['activeActions'][0]
        item.update(title=long, goal='练习目标' * 30)
        sheet = project(dict(activeActions=[item], shortfalls=dict(QUOTAS)))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            render_image(sheet)
        joined = ''.join(call.args[2] for call in draw.call_args_list)
        self.assertIn(long, joined)
        self.assertIn(item['goal'], joined)
        self.assertEqual(sheet.action_ids, (item['actionId'],))

    def test_empty_rotation_image_includes_module_shortages(self):
        sheet = project(dict(activeActions=[], shortfalls=dict(QUOTAS)))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            data = render_image(sheet)
        text = ' '.join(c.args[2] for c in draw.call_args_list)
        self.assertEqual(sheet.action_ids, ())
        self.assertIn('0 张谱面', text)
        self.assertIn('PB 缺 10 项、FLAG 缺 10 项、专项 缺 6 项、皇冠 缺 6 项', text)
        self.assertNotIn('下一页', text)
        with Image.open(BytesIO(data)) as image:
            image.verify()


if __name__ == '__main__':
    unittest.main()
