"""The unified Bot surface and unchanged V1 command boundary."""
from collections import Counter
from copy import deepcopy
from io import BytesIO
import os
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from taiko_application.commands import CommandContext
from taiko_application.commands.recommendation import RecommendationRequest, prepare_recommendation
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import BotCard, parse_request, project_bot, project_held, project_settlement, project_viewer, render_image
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
            'specialist': [d + ' · 游玩1次' for d in ('复合 · 突破', '手速 · 挑战', '爆发 · 进阶', '精度 · 巩固')],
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
        self.assertTrue(all(texts[stage + ' · 游玩1次'] == 1 for stage in ('巩固', '进阶', '挑战', '突破')))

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
        for label in ('16 首', '4 首', 'PB', '稳定', '分数线', '差 ', '可选挑战', '920,000', ' FC', ' DF', '候选不足', '鬼', 'ID', '比上次', '达成', '奖励', '另有'):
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

    def test_held_sheet_keeps_goal_order_and_draws_actual_progress_and_week_slot_separately(self):
        b = batch()
        states = ('played', 'pending', 'achieved', 'invalid', 'progressed', 'unknown')
        reward = ('counted', 'counted', 'open', 'full')
        facts = {}
        for index, a in enumerate(b['displayActions']):
            value = dict(pb=907000, flag=7, crown=2, specialist=None)[a['module']]
            facts[a['actionId']] = dict(state=states[index % len(states)], current=value, reward=reward[index % 4])
        sheet = project_held(b, facts)
        for section in sheet.sections:
            self.assertEqual([c.action_id for c in section.cards],
                             [a['actionId'] for a in b['displayActions'] if a['module'] == section.module])
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', return_value=None):
            render_image(sheet)
        visible = {c.args[2] for c in draw.call_args_list}
        for label in ('已游玩 · 尚未达成', '待游玩', '已达成目标', '目标已失效', '有进展', '继续练习',
                      '当前 907,000', '910,000',
                      '紫雅 → 紫雅', '已全连 → 全连'):
            self.assertIn(label, visible)
        self.assertNotIn('✓ 已达成目标', visible)  # the tick is drawn, not a glyph a font may lack
        for text in ('本周奖励机会尚未计入', '本周奖励机会已计入', '本周额度已满'):
            self.assertNotIn(text, visible)

    def test_mixed_sheet_shows_scores_without_reward_messages_or_false_completions(self):
        b = batch()
        facts = {a['actionId']: dict(state='pending', met=False) for a in b['displayActions']}
        facts.update({
            'pb/0': dict(state='unknown', display_only=True, met=True, current=914000, gold=True),
            'pb/1': dict(state='unknown', display_only=True, met=False, current=901000),
            'pb/2': dict(state='achieved', current=911000),
        })
        sheet = project_held(b, facts)
        cards = [c for s in sheet.sections if s.module == 'pb' for c in s.cards]
        self.assertEqual([c.progress for c in cards], ['当前达标', None, '已达成目标', '待游玩'])
        self.assertEqual([c.action_id for c in cards if c.done], ['pb/2'])
        self.assertFalse(cards[0].golden)
        recap = project_held(b, facts, settlement=True)
        self.assertEqual([c.action_id for s in recap.sections for c in s.cards], ['pb/2'])
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', return_value=None):
            render_image(sheet)
            render_image(recap)
        labels = [call.args[2] for call in draw.call_args_list]
        for expected in ('当前 914,000', '当前 901,000', '当前达标', '已达成 1 首'):
            self.assertIn(expected, labels)
        for word in ('参考', '奖励', '星砂', '金合格'):
            self.assertNotIn(word, ''.join(labels))

    def test_held_goal_met_by_the_valid_score_is_stamped_and_open_goals_show_their_share(self):
        b = batch()
        facts = {}
        for index, a in enumerate(b['displayActions']):
            module, met = a['module'], index % 2 == 0
            if module == 'specialist':
                facts[a['actionId']] = dict(state='achieved' if met else 'pending', current=None)
                continue
            score = 912000 if met else 905000
            value = dict(pb=score, flag=7 if met else 6, crown=2 if met else 1)[module]
            # History proves none of these: the standing comes from the fact's own verdict.
            facts[a['actionId']] = dict(state='unknown', current=value, met=met,
                                        score=None if module == 'crown' else score)
        sheet = project_held(b, facts)
        cards = [c for section in sheet.sections for c in section.cards]
        self.assertEqual([c.done for c in cards], [index % 2 == 0 for index in range(len(cards))])
        self.assertTrue(all(c.progress == '已达成目标' for c in cards if c.done))
        open_scores = [c for section in sheet.sections if section.module in ('pb', 'flag')
                       for c in section.cards if not c.done]
        self.assertEqual({c.progress for c in open_scores}, {'有进展 · 完成 50%'})
        self.assertEqual(sheet.action_ids, tuple(c.action_id for c in cards if not c.done))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw,                 patch.object(sheet_image, '_icon', return_value=None):
            png = render_image(sheet)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertEqual(texts['已达成 2/4'], 4)
        self.assertEqual(texts['达成'], 8)  # the pass stamp's text stand-in, once per achieved row
        self.assertEqual((texts['912,000'], texts['目标 910,000']), (2, 2))
        self.assertIn('发送「推荐歌曲 换一批」结算已达成目标并换歌', texts)
        self.assertNotIn('换歌请发送「推荐歌曲 换一批」', texts)
        if os.environ.get('QA_EVIDENCE_DIR'):
            (Path(os.environ['QA_EVIDENCE_DIR'])/'recommendation-held-standing.png').write_bytes(png)
        settled = project_held(b, facts, settlement=True)
        self.assertEqual([c.action_id for s in settled.sections for c in s.cards],
                         [c.action_id for c in cards if c.done])
        untouched = project_held(b, {a['actionId']: dict(state='pending', current=None, met=False)
                                     for a in b['displayActions']})
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw,                 patch.object(sheet_image, '_icon', return_value=None):
            render_image(untouched)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertIn('换歌请发送「推荐歌曲 换一批」', texts)
        self.assertEqual(texts['已达成 0/4'], 4)
        self.assertNotIn('达成', texts)

    def test_settlement_and_new_sheet_never_combine_old_and_new_rows(self):
        b = batch()
        actions = b['displayActions']
        rows = [dict(action=a, state='achieved', progress=None) for a in actions]
        rows[1] = dict(action=actions[1], state='progressed',
                       progress=dict(measure='high_score', before=897650, after=900000))
        previous = project_settlement(rows, paid={actions[0]['chart_id']})
        new = project_bot(dict(b, recap=rows))
        self.assertEqual(previous.action_ids, ())
        self.assertTrue(previous.settlement)
        self.assertFalse(new.settlement)
        self.assertTrue(all(len(s.cards)<=4 for s in (*previous.sections, *new.sections)))
        self.assertFalse(any(c.done or c.progress for s in new.sections for c in s.cards))
        self.assertCountEqual(new.action_ids, [a['actionId'] for a in actions])
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', side_effect=stub_icon):
            png = render_image(previous)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertIn('推荐歌曲 · 结算', texts)
        self.assertIn('有进展 · 分数 +2,350', texts)
        progressed = [c for section in previous.sections for c in section.cards if not c.done]
        self.assertEqual([c.action_id for c in progressed], [actions[1]['actionId']])
        self.assertFalse(hasattr(progressed[0], 'rewarded'))
        self.assertIn('已达成 3 · 尚未达成 1', texts)
        self.assertNotIn('换歌请发送「推荐歌曲 换一批」', texts)
        if os.environ.get('QA_EVIDENCE_DIR'):
            output = Path(os.environ['QA_EVIDENCE_DIR'])
            with patch.object(sheet_image, '_icon', return_value=None):
                (output/'recommendation-settlement.png').write_bytes(render_image(previous))
                (output/'recommendation-new.png').write_bytes(render_image(new))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.width, 1080)

    def test_progress_is_visible_but_has_no_completion_or_reward_stamp(self):
        actions = batch()['displayActions']
        rows = [dict(action=actions[i], state=state, progress=None) for i, state in enumerate(
            ('pending', 'unavailable', 'achieved'))]
        rows.append(dict(action=actions[3], state='progressed',
                         progress=dict(measure='high_score', before=1, after=2)))
        sheet = project_settlement(rows, paid={actions[2]['chart_id'], actions[3]['chart_id']})
        cards = [c for section in sheet.sections for c in section.cards]
        self.assertEqual([c.action_id for c in cards], [actions[2]['actionId'], actions[3]['actionId']])
        self.assertTrue(cards[0].done)
        self.assertFalse(cards[1].done)
        self.assertFalse(any(hasattr(c, 'rewarded') for c in cards))
        self.assertEqual(cards[1].progress, '有进展 · 分数 +1')
        self.assertEqual(sheet.action_ids, ())

    def test_progress_only_picture_reports_progress_without_award_stamps(self):
        actions = batch()['displayActions']
        rows = [dict(action=actions[0], state='progressed',
                     progress=dict(measure='high_score', before=897650, after=900000)),
                dict(action=actions[12], state='progressed',
                     progress=dict(measure='ng_cnt', before=5, after=2))]
        picture = project_settlement(rows)
        self.assertFalse(hasattr(picture, 'rewards'))
        with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw, \
                patch.object(sheet_image, '_icon', return_value=None):
            render_image(picture)
        texts = Counter(c.args[2] for c in draw.call_args_list)
        self.assertIn('有进展 · 分数 +2,350', texts)
        self.assertIn('有进展 · 不可 5 → 2', texts)
        self.assertIn('已达成 0 · 尚未达成 1', texts)
        self.assertNotIn('达成', texts)
        self.assertNotIn('奖励已发放', texts)

    def test_legacy_excess_settlement_records_still_have_at_most_four_rows(self):
        model = batch()['displayActions'][0]
        rows = [dict(action=dict(model, actionId=f'old-{i}'), state='achieved', progress=None) for i in range(6)]
        sheet = project_settlement(rows)
        self.assertLessEqual(max(len(s.cards) for s in sheet.sections), 4)
        self.assertEqual(sum(s.more for s in sheet.sections), 2)
        self.assertEqual(sheet.action_ids, ())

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
        self.assertEqual((texts['候选不足'], texts['暂时没有合适的目标'], texts['暂时没有适合的练习曲']), (0, 2, 1))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (1080, 2802 - 12 * sheet_image.ROW + font.size + 2))

    def test_four_by_four_clamps_old_capacity_and_renders_titles_and_footer(self):
        chinese = '明明低贱如土却想要夺走只属于我的重要之物。'
        english = 'The ephemeral dances in the primordial'
        japanese = 'ワールズエンド・ダンスホール ～ダンスフロアの夜～'
        mixed = '長い曲名の Song Title with Several Words ～スペシャルバージョン～'
        templates = {r['module']:r for r in batch()['displayActions']}
        for limit in (4, 5, 6):
            actions = []
            for module in QUOTAS:
                for i in range(limit):
                    n = len(actions) + 1
                    row = dict(templates[module], actionId=str(n), chart_id=f'song:{n}:course:4',
                               title=(chinese, english, japanese, mixed, '光', '回レ！雪月花')[i])
                    if module == 'specialist':
                        if i % 2:
                            row.update(kind='explore_chart', goal='练习基础节奏')
                        else:
                            row.update(kind='train_complex', goal='练习复合 · 突破',
                                       evidence={'details':{'fit':{'stage':'进阶'}}})
                    actions.append(row)
            sheet = project_bot(dict(displayActions=actions, displayPolicy={'limit':limit}))
            with patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
                png = render_image(sheet)
            texts = [c.args[2] for c in draw.call_args_list]
            selected = [row for module in QUOTAS for row in [a for a in actions if a['module'] == module][:4]]
            self.assertEqual(sheet.action_ids, tuple(r['actionId'] for r in selected))
            self.assertCountEqual([t for t in texts if t.startswith('ID ')],
                                  [f"ID {r['chart_id'].split(':')[1]}" for r in selected])
            self.assertNotIn('候选不足', texts)
            self.assertIn('基础探索', texts)
            self.assertIn('游玩1次', texts)
            self.assertIn('进阶 · 游玩1次', texts)
            self.assertIn('换歌请发送「推荐歌曲 换一批」', texts)
            self.assertFalse(any(t in ('D','B4','V1','V2') for t in texts))
            self.assertEqual(sum(t.startswith('明明低贱') for t in texts), 4)
            combined = ''.join(texts)
            self.assertEqual(combined.count(chinese), 4)
            with Image.open(BytesIO(png)) as image:
                for call in draw.call_args_list:
                    surface, xy, value, font, *_ = call.args
                    box = surface.textbbox(xy, value, font=font)
                    self.assertGreaterEqual(box[0], 0)
                    self.assertLessEqual(box[2], image.width)
                    self.assertLessEqual(box[3], image.height)
                # Each long Chinese title has two lines, separate from its ID and row rules.
                top = sheet_image.HEADER + sheet_image.GAP
                measure = ImageDraw.Draw(Image.new('L', (1, 1)))
                for number, section in enumerate(sheet.sections):
                    i = number * limit
                    layout = sheet_image._layout(measure, sheet_image.ROOT/'assets', section)
                    self.assertGreater(layout[0].height, sheet_image.ROW)
                    self.assertEqual(len(layout), 4)
                    j = texts.index(f'ID {i+1}')
                    first, second, meta = draw.call_args_list[j-2:j+1]
                    row_top = top + sheet_image.BAND + sheet_image.INSET
                    self.assertEqual(first.args[2]+second.args[2], chinese)
                    def bounds(call):
                        surface, xy, value, font, *_ = call.args
                        return surface.textbbox(xy, value, font=font)
                    self.assertGreaterEqual(bounds(first)[1], row_top)
                    self.assertLessEqual(bounds(first)[3], bounds(second)[1])
                    self.assertLess(bounds(second)[3], bounds(meta)[1])
                    self.assertLess(bounds(meta)[3], row_top+layout[0].height)
                    top += sheet_image._height(layout) + sheet_image.GAP
                if limit == 6 and os.environ.get('QA_EVIDENCE_DIR'):
                    out = Path(os.environ['QA_EVIDENCE_DIR'])
                    image.save(out/'recommendation-16-1080.png')
                    image.crop((0,image.height-500,image.width,image.height)).save(out/'recommendation-16-footer.png')
                    for width in (720, 390):
                        image.resize((width, round(width*image.height/image.width)),
                                     Image.Resampling.LANCZOS).save(out/f'recommendation-16-{width}.png')

    def test_mixed_title_wraps_at_words_and_keeps_terminal_punctuation(self):
        fonts = [sheet_image._font(32, True)]
        layout = lambda text, width: sheet_image.title_lines(text, width, fonts, sheet_image._width)[0]
        for title, width in [('The ephemeral dances in the primordial', 360),
                             ('明明低贱如土却想要夺走只属于我的重要之物。', 410),
                             ('日本語の歌名 Special Edition ～夜～', 320)]:
            lines = layout(title, width)
            self.assertEqual(len(lines), 2)
            self.assertEqual(''.join(lines).replace(' ', ''), title.replace(' ', ''))
            self.assertTrue(all(sheet_image._width(line, fonts[0]) <= width for line in lines))
        self.assertEqual(' '.join(layout('The ephemeral dances in the primordial', 360)),
                         'The ephemeral dances in the primordial')

    def test_long_title_that_fits_at_the_smallest_size_is_shown_in_full(self):
        title = '精度练习 - Special Edition'
        draw = ImageDraw.Draw(Image.new('RGB', (800, 64)))
        width = sheet_image.text_bbox(draw, title, sheet_image._font(30, True))[2]
        shown, font = sheet_image._fit(draw, title, width, range(38, 29, -2))
        self.assertEqual((shown, font.size), (title, 30))


if __name__ == '__main__':
    unittest.main()
