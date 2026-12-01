"""The unified Bot surface and unchanged V1 command boundary."""
import re
from types import SimpleNamespace
import unittest

from taiko_application.commands import CommandContext
from taiko_application.commands.recommendation import RecommendationRequest, prepare_recommendation
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import parse_request, render, visible_actions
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
        for text, output in [('推荐歌曲', ('query', 1)), ('歌曲推荐 第 2 页', ('query', 2)),
                             ('TaIkOrEc 换一批', ('rotate', 1)), ('推荐歌曲 刷新', ('refresh', 1))]:
            self.assertEqual(parse_request(text, ALIASES), output)
        for tail in ('PB', 'FLAG', '专项', '皇冠', '第0页', '试点 help', '反馈 ok', '紫雅 9星'):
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

    def test_merged_goals_are_paged_and_counted_as_one_chart(self):
        b = batch()
        text = render(b, 1)
        self.assertIn('29 张谱面 · 第1/6页', text)
        self.assertIn('PB 10 · FLAG 10 · 专项 6 · 皇冠 6', text)
        self.assertEqual(text.count('测试谱 shared · 鬼 ★9'), 1)
        self.assertIn('分数线 910,000 分，还差 10,000 分', text)
        self.assertIn('下一页「推荐歌曲 第2页」', text)
        ids = visible_actions(b, 1)
        self.assertEqual(len(ids), 8)
        self.assertTrue(all(f'{m}/1' in ids for m in QUOTAS))
        all_ids = [k for p in range(1, 7) for k in visible_actions(b, p)]
        self.assertCountEqual(all_ids, [a['actionId'] for a in b['activeActions']])
        self.assertEqual(render(b, 99), render(b, 6))
        self.assertEqual(visible_actions(b, 99), visible_actions(b, 6))
        for p in range(1, 7):
            self.assertNotRegex(render(b, p), r'Cohort|ESS|V1|V2|Rhythm Residual|信心|分项查看')

    def test_empty_rotation_and_progress(self):
        b = dict(activeActions=[], shortfalls=dict(QUOTAS))
        text = render(b, 1)
        self.assertIn('0 张谱面', text)
        self.assertIn('PB 缺 10 项、FLAG 缺 10 项、专项 缺 6 项、皇冠 缺 6 项', text)
        self.assertNotIn('下一页', text)
        self.assertEqual(visible_actions(b, 1), [])


if __name__ == '__main__':
    unittest.main()
