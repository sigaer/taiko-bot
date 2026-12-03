"""The unified Bot surface and unchanged V1 command boundary."""
from collections import Counter
from copy import deepcopy
from io import BytesIO
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from taiko_application.commands import CommandContext
from taiko_application.commands.recommendation import RecommendationRequest, prepare_recommendation
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import BotCard, parse_request, project_bot, project_viewer, render_image
from taiko_bot.portfolio.viewer_detail import project_detail
from taiko_bot.portfolio import sheet_image
from taiko_bot.runtime.player.center.recommendation_support.aliases import DIM_MAP

ALIASES = 'taikorec|推荐歌曲|歌曲推荐'


def batch():
    labels = {'flag': ('粉雅，当前 900000 分', '取得紫雅'),
              'pb': ('当前 PB 900,000', '稳定达到 910,000 分'),
              'specialist': ('当前 PB 900,000', '练习复合 · 突破'), 'crown': ('已通关', '全连 FC')}
    return dict(batchId='batch', displayActions=[
        dict(module=m, kind=m+'_goal', chart_id=f'{m}-{i}', actionId=f'{m}/{i}', title=f'测试谱 {m}-{i}',
             course=4, stars=9, currentScore=900000, target=910000, status=status, goal=goal,
             reason='private reason', evidence={'private': True})
        for m, (status, goal) in labels.items() for i in range(4)])


def stub_icon(path, size, ghost=False, trim=False):
    return Image.new('RGBA', (size, size), (0, 0, 0, 255))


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

    def test_song_list_labels_and_receipt_follow_the_same_cards(self):
        b = batch()
        pb = next(a for a in b['displayActions'] if a['module'] == 'pb')
        pb['challenge'] = 920000
        specialist = [a for a in b['displayActions'] if a['module'] == 'specialist']
        for action, goal in zip(specialist, ('复合 · 突破', '手速 · 挑战', '爆发 · 进阶', '精度 · 巩固')):
            action['goal'] = f'练习{goal}'
        crown = [a for a in b['displayActions'] if a['module'] == 'crown']
        crown[0].update(kind='dondaful_combo', status='已全连', goal='全良 DF')
        crown[1].update(kind='clear', status='未通关', goal='通关')
        sheet = project_bot(b)
        self.assertEqual([section.module for section in sheet.sections], list(QUOTAS))
        self.assertCountEqual(sheet.action_ids, [a['actionId'] for a in b['displayActions']])
        self.assertNotIn('private', repr(sheet))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon) as icons:
            png = render_image(sheet)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual((image.format, image.n_frames), ('PNG', 1))
            self.assertEqual(image.size, (1080, 2802))
            for call in draw.call_args_list:
                surface, (x, y), text, font, *_ = call.args
                self.assertGreaterEqual(x, 0)
                self.assertLessEqual(x + sheet_image._width(text, font), surface._image.width)
                self.assertLessEqual(surface.textbbox((x, y), text, font=font)[3], surface._image.height)
        positions = {c.args[2]: c.args[1] for c in draw.call_args_list}
        texts = Counter(c.args[2] for c in draw.call_args_list)
        banners = []
        for label in sheet_image.MODULE_LABELS.values():
            banner, = (c for c in draw.call_args_list if c.args[2] == label)
            self.assertEqual((banner.args[4], banner.kwargs['stroke_fill']), (sheet_image.WHITE, sheet_image.BLACK))
            self.assertEqual(banner.args[1][0], sheet_image.MARGIN + sheet_image.PAD)
            banners.append(banner.args[1][1])
        self.assertEqual(banners, sorted(banners))
        self.assertEqual(len(set(sheet_image.MODULE_COLORS.values())), 4)
        title_x = sheet_image.MARGIN + sheet_image.PAD + sheet_image.TAG_WIDTH + sheet_image.TITLE_GAP
        for i, section in enumerate(sheet.sections):
            for card in section.cards:
                x, y = positions[card.title]
                self.assertEqual(x, title_x)
                self.assertGreater(y, banners[i])
                self.assertLess(y, (banners + [image.height])[i + 1])
        expected = {
            'pb': ['900,000 → 910,000'] * 4,
            'flag': ['粉雅 → 紫雅'] * 4,
            'specialist': [d + ' · 游玩1次' for d in ('复合', '手速', '爆发', '精度')],
            'crown': ['已全连 → 全良', '未通关 → 通关'] + ['已通关 → 全连'] * 2,
        }
        for section in sheet.sections:
            self.assertEqual([c.lines for c in section.cards], [(v,) for v in expected[section.module]])

        right = sheet_image.WIDTH - sheet_image.MARGIN - sheet_image.PAD
        targets = [c for c in draw.call_args_list if c.args[2] == '910,000']
        self.assertEqual((len(targets), texts['当前 900,000']), (4, 4))
        for target in targets:
            surface, (x, _), text, font, fill = target.args
            self.assertEqual(fill, sheet_image.MODULE_COLORS['pb'])
            self.assertAlmostEqual(x + sheet_image._width(text, font), right)
            self.assertGreater(x, title_x + sheet_image.text_bbox(surface, '测试谱 pb-0', sheet_image._font(38, True))[2])
        for direction in ('复合', '手速', '爆发', '精度'):
            chip, = (c for c in draw.call_args_list if c.args[2] == direction)
            self.assertEqual(chip.args[4], sheet_image.WHITE)
        self.assertEqual(texts['游玩1次'], 4)

        # Badges and crowns replace their text. A crown not yet earned is the ghosted clear crown.
        icon = sheet_image.ROOT / 'assets/icons'
        requested = Counter(c.args for c in icons.call_args_list)
        self.assertEqual(requested, Counter({
            (icon / 'diff/4.png', 60): 16,
            (icon / 'rank/6.png', 48, False, True): 4, (icon / 'rank/7.png', 72, False, True): 4,
            (icon / 'crown/full.png', 48, False, True): 1, (icon / 'crown/dondaful.png', 72, False, True): 1,
            (icon / 'crown/clear.png', 48, True, True): 1, (icon / 'crown/clear.png', 72, False, True): 1,
            (icon / 'crown/clear.png', 48, False, True): 2, (icon / 'crown/full.png', 72, False, True): 2}))
        for line in expected['flag'] + expected['crown'] + expected['pb'] + expected['specialist']:
            self.assertNotIn(line, positions)
        for label in ('16 首', '4 首', 'PB', '稳定', '分数线', '差 ', '可选挑战', '巩固', '进阶',
                      '挑战', '突破', '920,000', ' FC', ' DF', '候选不足', '鬼', 'ID', '比上次', '达成', '奖励', '另有'):
            self.assertNotIn(label, ' '.join(positions))
        heading, = (c for c in draw.call_args_list if c.args[2] == '推荐歌曲')
        self.assertAlmostEqual(heading.args[1][0] + sheet_image._width('推荐歌曲', heading.args[3]) / 2,
                               image.width / 2)

    def test_rows_fall_back_to_text_without_optional_icons(self):
        b = batch()
        b['displayActions'][0].update(status='未知档，当前 1 分', goal='取得神秘档')
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', return_value=None):
            render_image(project_bot(b))
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual((texts['未知档 → 神秘档'], texts['粉雅 → 紫雅'], texts['已通关 → 全连']), (1, 3, 4))
        self.assertEqual(texts['鬼★9'], 16)
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon):
            render_image(project_bot(b))
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual((texts['未知档 → 神秘档'], texts['粉雅 → 紫雅'], texts['鬼★9'], texts['★9']), (1, 0, 0, 16))

    def test_previous_sheet_outcomes_song_ids_and_progress(self):
        b = batch()
        for number, item in enumerate(b['displayActions'], start=101):
            item['chart_id'] = f'song:{number}:course:4'
        shown = {a['actionId']: a for a in b['displayActions']}
        before = project_bot(b)
        self.assertIsInstance(before.sections[0].cards[0], BotCard)
        self.assertEqual(before.sections[0].cards[0].song_id, '105')
        self.assertFalse(before.rewards or any(c.done or c.progress or c.rewarded for s in before.sections for c in s.cards))

        def earlier(module, number, **fields):
            row = dict(shown[f'{module}/0'], actionId=f'old-{module}', chart_id=f'song:{number}:course:4',
                       title=f'上次 {module}', evidence={'private': True})
            row.update(fields)
            return dict(action=row, state='achieved', progress=None)

        b['recap'] = [
            earlier('pb', 901, target=905000), earlier('flag', 902), earlier('crown', 903),
            earlier('specialist', 904, goal='练习手速 · 挑战'),
            dict(action=shown['pb/1'], state='progressed', progress=dict(measure='high_score', before=897650, after=900000)),
            dict(action=shown['crown/2'], state='progressed', progress=dict(measure='ng_cnt', before=5, after=2)),
            dict(action=shown['crown/3'], state='progressed', progress=dict(measure='ok_cnt+ng_cnt', before=30, after=12)),
            # Progress on a chart that this batch no longer shows has no row to mark.
            dict(action=dict(shown['flag/0'], chart_id='song:999:course:4'), state='progressed',
                 progress=dict(measure='high_score', before=1, after=2))]
        original = deepcopy(b)
        # Makina paid three charts at this update: two stamped rows and one that is not on the sheet.
        sheet = project_bot(b, paid=frozenset({'song:901:course:4', 'song:903:course:4', 'song:555:course:4'}))
        self.assertEqual(b, original)
        self.assertNotIn('private', repr(sheet))
        self.assertEqual((sheet.rewards, project_bot(b).rewards), (3, 0))
        self.assertEqual({c.action_id for s in sheet.sections for c in s.cards if c.rewarded}, {'old-pb', 'old-crown'})
        self.assertFalse(any(c.rewarded for s in project_bot(b).sections for c in s.cards))
        self.assertCountEqual(sheet.action_ids, shown)
        done = {s.module: [c for c in s.cards if c.done] for s in sheet.sections}
        self.assertEqual({m: [(c.action_id, c.lines) for c in cards] for m, cards in done.items()},
                         dict(pb=[('old-pb', ('905,000',))], flag=[('old-flag', ('紫雅',))],
                              specialist=[('old-specialist', ('手速',))], crown=[('old-crown', ('全连',))]))
        for section in sheet.sections:
            self.assertEqual([c.done for c in section.cards], [True] + [False] * 4)
        self.assertEqual({c.action_id: c.progress for s in sheet.sections for c in s.cards if c.progress},
                         {'pb/1': '比上次 +2,350', 'crown/2': '不可 5 → 2', 'crown/3': '可与不可 30 → 12'})

        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon) as icons:
            png = render_image(sheet)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (1080, 2802 + 4 * sheet_image.DONE_ROW + 56))
            for call in draw.call_args_list:
                surface, (x, y), text, font, *_ = call.args
                self.assertGreaterEqual(x, 0)
                self.assertLessEqual(x + sheet_image._width(text, font), surface._image.width)
        self.assertEqual([texts[f'ID {number}'] for number in range(101, 117)], [1] * 16)
        self.assertFalse(any(text.startswith('ID 90') for text in texts))  # stamped rows carry no lookup ID
        self.assertEqual((texts['比上次 +2,350'], texts['不可 5 → 2'], texts['可与不可 30 → 12']), (1, 1, 1))
        self.assertEqual((texts['905,000'], texts['手速'], texts[sheet_image.REWARD_NOTE.format(3)]), (1, 1, 1))
        self.assertEqual(texts[sheet_image.REWARDED], 2)
        self.assertNotIn('候选不足', texts)
        self.assertFalse(any(text.startswith('另有') for text in texts))
        icon = sheet_image.ROOT / 'assets/icons'
        requested = Counter(c.args for c in icons.call_args_list)
        self.assertEqual(requested[(icon / 'dani/2.png', 66, False, True)], 4)
        self.assertEqual((requested[(icon / 'rank/7.png', 48, False, True)],
                          requested[(icon / 'crown/full.png', 48, False, True)]), (1, 1))
        positions = {c.args[2]: c.args[1][1] for c in draw.call_args_list}
        for module in QUOTAS:  # an achieved row leads its module
            self.assertLess(positions[f'上次 {module}'], positions[f'测试谱 {module}-0'])
            self.assertGreater(positions[f'上次 {module}'], positions[sheet_image.MODULE_LABELS[module]])

        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', return_value=None):
            render_image(project_bot(b))
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual((texts['达成'], texts['紫雅'], texts['全连'], texts[sheet_image.REWARDED]), (4, 1, 1, 0))
        self.assertFalse(any('真希奈' in text for text in texts))

    def test_a_module_leads_with_at_most_four_achieved_rows(self):
        b = batch()
        model = next(a for a in b['displayActions'] if a['module'] == 'pb')
        b['recap'] = [dict(action=dict(model, actionId=f'old-{n}', chart_id=f'song:{900 + n}:course:4', title=f'上次 {n}'),
                           state='achieved', progress=None) for n in range(6)]
        sheet = project_bot(b, paid=frozenset({'song:905:course:4'}))
        pb = next(s for s in sheet.sections if s.module == 'pb')
        # The rewarded row is kept even though it was achieved last; two rows are only counted.
        self.assertEqual([c.action_id for c in pb.cards if c.done], ['old-5', 'old-0', 'old-1', 'old-2'])
        self.assertEqual(([c.done for c in pb.cards], pb.more), ([True] * 4 + [False] * 4, 2))
        self.assertEqual([s.more for s in sheet.sections if s.module != 'pb'], [0, 0, 0])
        self.assertCountEqual(sheet.action_ids, [a['actionId'] for a in b['displayActions']])
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon):
            png = render_image(sheet)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual((texts['另有 2 首达成'], texts[sheet_image.MODULE_NOTES['pb']]), (1, 0))
        self.assertEqual((texts['上次 4'], texts['上次 3'], texts['上次 5']), (0, 0, 1))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (1080, 2802 + 4 * sheet_image.DONE_ROW + 56))

    def test_viewer_data_and_filtered_expansion_preserve_frozen_material(self):
        b = batch()
        pb = next(a for a in b['displayActions'] if a['module'] == 'pb')
        pb.update(challenge=920000, lifecycle={'field': 'high_score', 'threshold': 910000},
                  evidence={'confidence': '中', 'summary': '稳定估计', 'b4': {'private': True},
                            'details': {'scoreCeiling': 1000000, 'raw': {'private': True}}})
        b.update(activeActions=list(b['displayActions']), candidatePool=list(b['displayActions']))
        original = deepcopy(b)
        viewer = project_viewer(b)
        self.assertEqual(viewer.batch_id, b['batchId'])
        self.assertEqual(viewer.action_ids, project_bot(b).action_ids)
        score, flag, special, crown = (s.cards[0] for s in viewer.sections)
        self.assertEqual((score.current_score, score.target, score.score_gap, score.challenge),
                         (900000, 910000, 10000, 920000))
        self.assertEqual((flag.target, flag.score_gap), (910000, 10000))
        self.assertEqual(special.training_stage, '突破')
        self.assertEqual((crown.status, crown.goal), ('已通关', '全连 FC'))
        self.assertNotIn('private', repr(viewer))
        detail = project_detail(pb)
        self.assertEqual(detail.card, score)
        self.assertEqual((detail.reason, detail.confidence, detail.summary), ('private reason', '中', '稳定估计'))
        self.assertEqual(detail.evidence_details, {'scoreCeiling': 1000000})
        self.assertEqual(detail.lifecycle, pb['lifecycle'])
        self.assertEqual(b, original)

    def test_long_titles_remain_in_public_data_and_fit_the_row(self):
        title = 'LongSongName' * 13 + '★特別版'
        item = batch()['displayActions'][0]
        item['title'] = title
        sheet = project_bot(dict(displayActions=[item]))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon):
            png = render_image(sheet)
        self.assertEqual(sheet.sections[1].cards[0].title, title)
        clipped, = (c for c in draw.call_args_list if c.args[2].endswith('…'))
        surface, (title_x, _), text, font, _ = clipped.args
        self.assertEqual(font.size, 30)
        goal = sheet_image.WIDTH - sheet_image.MARGIN - sheet_image.PAD - (72 + 34 + 48 + 4)
        self.assertLessEqual(title_x + sheet_image.text_bbox(surface, text, font)[2] + 28, goal)
        self.assertEqual(sheet.action_ids, (item['actionId'],))
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual((texts['候选不足'], texts['这一类暂时没有合适的歌']), (4, 3))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (1080, 2802 - 12 * sheet_image.ROW))

    def test_long_title_that_fits_at_the_smallest_size_is_shown_in_full(self):
        title = '精度练习 - Special Edition'
        draw = ImageDraw.Draw(Image.new('RGB', (800, 64)))
        width = sheet_image.text_bbox(draw, title, sheet_image._font(30, True))[2]
        shown, font = sheet_image._fit(draw, title, width, range(38, 29, -2))
        self.assertEqual((shown, font.size), (title, 30))


if __name__ == '__main__':
    unittest.main()
