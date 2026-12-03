"""Global copy/DTO contracts only; no Bot instance or simulated QQ conversation."""
import ast
from copy import deepcopy
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from taiko_bot.makina.notices import Notice
from taiko_bot.makina.reason_codes import NoticeCode, ReasonCode, REASONS, reason_code
from taiko_bot.makina.qq import Command, parse
from taiko_bot.makina.presentation import render
from taiko_bot.makina.display_projection import project
from taiko_bot.makina.presentation import copy
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.presentation.models import ChartDisplay
from taiko_bot.makina.presentation.render import help_reply
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.makina.service import _prepare

CHART = 'song:9:course:4'
FORBIDDEN = ('song:', ':course:', 'songcourse', 'Chart ID', 'chartId', 'publicationId', 'actionId',
             'fingerprint', 'lifecycle', 'merge_topology', 'Evidence Grade', 'Unknown', 'raw_cap',
             'CompensationTier', 'MissionCompleted', 'Publication', 'baseline', 'EXP', 'FLAG', 'Specialist',
             '初始上限', '同谱差额', '原始成长值', '沿用原推荐目标', '绑定原推荐动作')


def state(category='replay', *, kind='play', field='high_score', threshold=970300, status='offered'):
    action = dict(batchId='private-batch', actionId='private-action', module='pb',
                  kind='stable_pb', goal='稳定达到 970,300 分', chartId=CHART)
    spec = dict(category=category, behavior_category=category, kind=kind, chart=CHART,
                title='song:untrusted:course:4', goal=action['goal'], action=action,
                predicate=dict(module='pb', kind='stable_pb', lifecycle=dict(field=field, threshold=threshold)))
    return dict(profile=dict(level=1, exp=0, level_progress=0, level_needed=80, sand=0,
                bond_level=1, bond=0, bond_progress=0, bond_needed=5),
        cycle=dict(start=1795968000, end=1796572800, normalized_growth=0, paid_tiers=0,
                   cycle_quality='full', status='open'),
        missions=[dict(id=16, status=status, spec=spec, base_points=2, reason='', grade='Unknown')],
        rewards=[], history=[], rewards_total=0, history_total=0, notice=Notice())


def catalog():
    return {CHART: ChartDisplay('中文の歌 · アンバー', '鬼谱', 9)}


class PresentationTests(unittest.TestCase):
    def clean(self, reply):
        for value in (reply.text, *(label for label, _ in reply.controls)):
            for token in FORBIDDEN:
                self.assertNotIn(token.lower(), value.lower())
            self.assertNotRegex(value, r'\b(?:PB|T[1-5])\b')

    def test_every_page_notice_status_and_empty_branch(self):
        names = ('主页', '成长', '羁绊', '周计划', '状态', '任务', '委托', '详情', '接受', '放弃', '结算', '奖励', '历史')
        checks = 0
        for name in names:
            for phase in ('open', 'grace', 'closed'):
                for status in copy.STATUS:
                    data = state(status=status)
                    data['cycle']['status'] = phase
                    for notice in NoticeCode:
                        data['notice'] = Notice(notice, ReasonCode.SOURCE_INTERVAL_INVALID, 2)
                        reply = render(project(Command(name, number=16), data, catalog()))
                        self.clean(reply)
                        checks += 1
            for page in (1, 2, 999):
                data = state()
                data['missions'] = []
                data['cycle']['cycle_quality'] = 'insufficient'
                self.clean(render(project(Command(name, number=16, page=page), data, {})))
        self.assertGreater(checks, 2000)
        print(f'copy_branch_combinations={checks}')
        self.clean(help_reply())
        self.assertIsNone(parse('other command'))
        self.assertEqual(parse('真希奈 不支持的功能').page_name, '用法')

    def test_authoritative_chinese_japanese_names_difficulties_stars_and_missing_metadata(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            rows = [dict(id=9, song_name='琥珀之光', shelf_status=0, level_4=9),
                    dict(id=10, song_name='インベーダーインベーダー', shelf_status=0, level_5=10)]
            for name in ('song_data.json', 'song_data_raw.json'):
                Path(root, name).write_text(json.dumps(rows, ensure_ascii=False))
            actual = load_catalog(root)
            self.assertEqual(actual[CHART], ChartDisplay('琥珀之光', '鬼谱', 9))
            self.assertEqual(actual['song:10:course:5'], ChartDisplay('インベーダーインベーダー', '里谱', 10))
            self.assertEqual(set(copy.DIFFICULTIES.values()), {'简单谱', '普通谱', '困难谱', '鬼谱', '里谱'})
            reply = render(project(Command('详情', number=16), state(), actual))
            self.assertIn('琥珀之光 · 鬼谱 · 9★', reply.text)
            self.clean(reply)
            missing = render(project(Command('详情', number=16), state(), {}))
            self.assertIn(copy.MISSING_CHART, missing.text)
            self.clean(missing)

    def test_replay_and_discovery_do_not_require_the_source_score_goal(self):
        for category in ('replay', 'discovery'):
            reply = render(project(Command('详情', number=16), state(category), catalog()))
            self.assertIn('来自本周为你挑选的歌曲', reply.text)
            self.assertNotIn('970,300', reply.text)
            self.assertIn('首次游玩' if category == 'discovery' else '再游玩一次', reply.text)
            self.clean(reply)

    def test_goals_are_derived_from_frozen_predicates_not_raw_copy(self):
        for category, field, target, expected in (
            ('score_growth', 'high_score', 970300, '个人最佳成绩提升到 970,300 分'),
            ('score_growth', 'best_score_rank', 7, '成绩等级提升到紫雅'),
            ('crown', 'clear_cnt', 1, '通关皇冠'),
            ('crown', 'full_combo_cnt', 1, '全连皇冠'),
            ('crown', 'dondaful_combo_cnt', 1, '全良皇冠'),
            ('specialist', '', None, '专项练习')):
            data = state(category, field=field, threshold=target)
            data['missions'][0]['spec']['goal'] = 'Unknown lifecycle Publication raw_cap'
            self.assertIn(expected, render(project(Command('详情', number=16), data, catalog())).text)
            self.clean(render(project(Command('详情', number=16), data, catalog())))
        for behavior in ('score_growth', 'specialist', 'crown'):
            data = state(behavior, field='high_score' if behavior == 'score_growth' else 'full_combo_cnt',
                         threshold=970300 if behavior == 'score_growth' else 1)
            data['missions'][0]['spec'].update(category='commission', behavior_category=behavior)
            self.clean(render(project(Command('详情', number=16), data, catalog())))

    def test_every_diagnostic_error_reward_event_and_old_history_is_safe(self):
        for raw in (*REASONS, 'Unknown fingerprint ' + CHART, ''):
            data = state()
            data['missions'][0]['reason'] = raw
            data['notice'] = Notice(NoticeCode.CANNOT_ACCEPT, reason_code(raw))
            self.clean(render(project(Command('详情', number=16), data, catalog())))
        for code in ReasonCode:
            self.clean(SimpleNamespace(text=copy.feedback(code), controls=()))
        for code in copy.NATIVE_ERRORS.values():
            self.clean(SimpleNamespace(text=copy.feedback(code), controls=()))
        for quality in ('full', 'limited', 'insufficient'):
            for tier in range(6):
                data = state()
                data['cycle'].update(cycle_quality=quality, paid_tiers=tier)
                data['history'] = [dict(at=1796193055, kind=event, reason='Publication Unknown EXP T5 fingerprint')
                                   for event in (*copy.EVENTS, 'unrecognized_internal_event')]
                data['history_total'] = len(data['history'])
                data['rewards'] = [dict(at=1796193055, tier=tier, kind=event, mission_id=None,
                    raw=2, exp=10, sand=5, bond=1, reason='Unknown raw reason') for event in
                    ('WeeklyTier', 'CompensationTier', 'MissionCompleted', 'CompensationMission', 'WeeklyBond', 'CompensationBond')]
                data['rewards_total'] = len(data['rewards'])
                for page in ('主页', '周计划', '历史', '奖励'):
                    self.clean(render(project(Command(page), data, catalog())))

    def test_strict_dto_boundary_and_final_guard_reject_raw_objects(self):
        data = state()
        original = deepcopy(data)
        screen = project(Command('详情', number=16), data, catalog())
        self.assertEqual(data, original)
        with self.assertRaises(TypeError):
            render(data)
        with self.assertRaises(TypeError):
            render(asdict(screen))
        bad = replace(screen.practices[0], goal='Unknown lifecycle song:9:course:4')
        with self.assertRaises(UnsafeCopy):
            render(replace(screen, practices=(bad,)))

    def test_history_and_rewards_name_the_practice_without_reading_raw_reason(self):
        data = state()
        record = dict(at=1796193055, practice_spec=json.dumps(data['missions'][0]['spec']),
                      kind='MissionCompleted', reason='Unknown Publication fingerprint', mission_id=16,
                      raw=2, exp=0, sand=0, bond=0, tier=None)
        data.update(history=[record], history_total=1, rewards=[record], rewards_total=1)
        for page in ('奖励', '历史'):
            reply = render(project(Command(page), data, catalog()))
            self.assertIn('中文の歌 · アンバー · 鬼谱 · 9★', reply.text)
            self.clean(reply)

    def test_source_metadata_leak_is_hidden_and_does_not_record_exposure(self):
        from taiko_bot.makina.presentation.safety import safe_name
        for token in FORBIDDEN:
            self.assertEqual(safe_name(token), '')
        data = state('score_growth')
        view = project(Command('详情', number=16), data, {})
        self.assertFalse(view.practices[0].exposure_eligible)
        self.clean(render(view))

    def test_a_diagnostic_alone_never_claims_a_practice_is_complete(self):
        data = state(status='accepted')
        data['missions'][0]['reason'] = '已验证目标'
        reply = render(project(Command('详情', number=16), data, catalog()))
        self.assertNotIn('已经完成', reply.text)
        self.assertIn('暂时无法确认', reply.text)

    def test_recommendation_receipts_stay_private_and_attendance_is_not_target_exposure(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            rows = [dict(id=9, song_name='中文の歌', shelf_status=0, level_4=9)]
            for name in ('song_data.json', 'song_data_raw.json'):
                Path(root, name).write_text(json.dumps(rows))
            for category, expected in (('replay', ()), ('score_growth', (('private-batch', 'private-action'),))):
                data = state(category)
                engine = SimpleNamespace(execute=lambda *args, **kwargs: data)
                grant = SimpleNamespace(_songs=root, verify=lambda: None,
                                        actions=lambda: (data['missions'][0]['spec']['action'],))
                prepared = _prepare(engine, grant, Command('详情', number=16), 1796193055)
                self.assertEqual(prepared.shown, expected)
                self.clean(prepared.reply)
                self.assertNotIn('private-action', prepared.reply.text)

    def test_weekly_image_and_detail_buttons_cover_all_practices(self):
        from copy import deepcopy
        from taiko_bot.makina.presentation.controls import practice_page
        data = state()
        template = data['missions'][0]
        data['missions'] = []
        for number in range(1, 18):
            row = deepcopy(template)
            row['id'] = number
            data['missions'].append(row)
        screen = project(Command('任务'), data, catalog())
        reply = render(screen)
        self.assertEqual([r.number for r in practice_page(screen)], list(range(1, 18)))
        self.assertEqual(reply.text.count('日常陪伴'), 1)
        for n in range(1, 18):
            self.assertIn(f'练习 {n} ·', reply.text)
        self.assertEqual(render(project(Command('任务', page=2), data, catalog())).text, reply.text)
        seen = []
        for index in range(1, 4):
            buttons = render(project(Command('选择练习', page=index), data, catalog())).controls
            self.assertLessEqual(len(buttons), 10)
            seen.extend(int(c.split()[-1]) for _, c in buttons if c.startswith('makina 详情 '))
        self.assertEqual(seen, list(range(1, 18)))

    def test_receipts_cover_full_image_and_only_visible_commissions(self):
        from copy import deepcopy
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            rows = [dict(id=9, song_name='中文の歌', shelf_status=0, level_4=9)]
            for name in ('song_data.json', 'song_data_raw.json'):
                Path(root, name).write_text(json.dumps(rows))
            data = state('score_growth')
            template = data['missions'][0]
            data['missions'] = []
            for number in range(1, 10):
                row = deepcopy(template)
                row['id'] = number
                row['spec']['action']['actionId'] = f'private-action-{number}'
                data['missions'].append(row)
            engine = SimpleNamespace(execute=lambda *args, **kwargs: data)
            grant = SimpleNamespace(_songs=root, verify=lambda: None,
                actions=lambda: tuple(row['spec']['action'] for row in data['missions']))
            prepared = _prepare(engine, grant, Command('任务', page=2), 1796193055)
            self.assertEqual(prepared.shown, tuple(('private-batch', f'private-action-{n}') for n in range(1, 10)))
            for row in data['missions']:
                row['spec']['category'] = 'commission'
            page = _prepare(engine, grant, Command('委托', page=2), 1796193055)
            self.assertEqual(page.shown, tuple(('private-batch', f'private-action-{n}') for n in (4, 5, 6)))
            picker = _prepare(engine, grant, Command('选择练习', page=2), 1796193055)
            self.assertEqual(picker.shown, ())

    def test_all_low_level_reason_literals_have_stable_codes(self):
        base = Path(__file__).resolve().parents[2] / 'taiko_bot/makina'
        found = set()
        for filename in ('evidence.py', 'candidates.py'):
            tree = ast.parse((base / filename).read_text())
            for fn in (node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                       and node.name in ('accept_reason', 'superseded_reason', 'invalid_reason', 'normalize')):
                for node in ast.walk(fn):
                    value = None
                    if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant):
                        value = node.value
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'result' and node.args:
                        value = node.args[0]
                    if value is not None:
                        found.update(part.value for part in ast.walk(value)
                                     if isinstance(part, ast.Constant) and isinstance(part.value, str))
        self.assertTrue(found)
        self.assertFalse(found - REASONS.keys(), found - REASONS.keys())

    def test_no_business_diagnostic_or_exception_is_sent_directly(self):
        path = Path(__file__).resolve().parents[2] / 'taiko_bot/runtime/player/makina.py'
        calls = [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'send']
        self.assertTrue(calls)
        for call in calls:
            self.assertIsInstance(call.args[0], ast.Call)
            self.assertIsInstance(call.args[0].func, ast.Attribute)
            self.assertEqual(call.args[0].func.attr, 'feedback')
