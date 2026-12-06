"""One-way conversion from business read models to whitelisted display DTOs."""
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from .collection_projection import project_collection
from .legacy_projection import project_legacy
from .adaptive import CONFIG, level
from .notices import Notice
from .reason_codes import ReasonCode, reason_code
from .presentation import copy
from .presentation.models import (ChartDisplay, HistoryDisplay, NoticeDisplay, PracticeDisplay, ProfileDisplay,
                     RewardDisplay, ScreenDisplay, WeekDisplay)

ZONE = ZoneInfo('Asia/Shanghai')
BADGES = {2: '白粹', 3: '铜粹', 4: '银粹', 5: '金雅', 6: '粉雅', 7: '紫雅', 8: '极'}
DIRECTIONS = {'train_complex': '复合', 'train_stamina': '体力', 'train_burst': '爆发',
              'train_accuracy_power': '精度', 'train_accuracy': '精度', 'train_speed': '速度',
              'train_rhythm': '节奏', 'train_high_speed_processing': '高速处理'}


def _day(value):
    return datetime.fromtimestamp(value, ZONE).strftime('%m-%d')


def _goal(spec):
    category = spec.get('behavior_category') or spec['category']
    predicate = spec.get('predicate') or {}
    rule = predicate.get('lifecycle') or {}
    if (spec.get('action') or {}).get('kind') == 'explore_chart':
        return '游玩一次基础练习谱面', '游玩这张谱面一次，更新成绩后自动核验。', True
    if category == 'replay':
        return '再游玩一次这张谱面', '再游玩一次，更新成绩后自动核验。', True
    if category == 'discovery':
        return '初次游玩这张谱面', '首次游玩这张谱面，更新成绩后自动核验。', True
    if category == 'specialist':
        action = spec.get('action') or {}
        direction = DIRECTIONS.get(action.get('kind'))
        label = f'完成{direction}专项练习' if direction else '完成专项练习'
        stage = {'巩固': '巩固练习', '进阶': '进阶练习', '挑战': '挑战练习'}.get(action.get('trainingStage'))
        if stage:
            label += ' · ' + stage
        return label, '游玩这张谱面一次，更新成绩后自动核验。', bool(direction and stage)
    target = rule.get('threshold')
    if category == 'score_growth' and rule.get('field') == 'high_score' and type(target) is int and target > 0:
        return (f'将个人最佳成绩提升到 {target:,} 分',
                f'将这张谱面的个人最佳成绩提升到 {target:,} 分，更新成绩后自动核验。', True)
    if category == 'score_growth' and rule.get('field') == 'best_score_rank' and type(target) is int and target in BADGES:
        return (f'将成绩等级提升到{BADGES[target]}',
                f'达到{BADGES[target]}，更新成绩后自动核验。', True)
    if category == 'crown':
        goal = {'clear_cnt': '通关皇冠', 'full_combo_cnt': '全连皇冠',
                'dondaful_combo_cnt': '全良皇冠'}.get(rule.get('field'))
        if goal and type(target) is int and target == 1:
            return f'获得{goal}', f'获得这张谱面的{goal}，更新成绩后自动核验。', True
    return '练习目标暂时无法显示', '先查看其他练习，稍后再来看看这项目标。', False


PROGRESS = {'pending': '待游玩', 'played': '已游玩 · 尚未达标', 'progressed': '有进展',
            'achieved': '已达成目标', 'unknown': '暂时无法确认', 'invalid': '目标已失效'}
REWARD = {'open': '本周奖励机会尚未计入', 'counted': '本周奖励机会已计入', 'full': '本周额度已满'}


def _measurement(spec, progress):
    value = progress.get('current')
    module = (spec.get('predicate') or {}).get('module')
    if type(value) is int:
        if module == 'pb':
            return f'当前最佳 {value:,} 分'
        if module == 'flag':
            return '当前徽章 · ' + ({0: '无徽章', 1: '无徽章', **BADGES}.get(value, '暂时无法确认'))
        if module == 'crown' and 0 <= value <= 3:
            return '当前皇冠 · ' + ('无皇冠', '通关', '全连', '全良')[value]
    return ''


def _practice(row, catalog, group=0):
    spec = row['spec']
    chart = catalog.get(spec['chart'], ChartDisplay())
    goal, condition, known_goal = _goal(spec)
    feedback = reason_code(row.get('reason'))
    if feedback == ReasonCode.VERIFIED and row['status'] != 'completed':
        feedback = ReasonCode.COUNTER_UNKNOWN
    progress = row.get('progress') or {}
    return PracticeDisplay(row['id'], copy.TRACKS.get(spec['category'], '本周练习'),
        copy.STATUS.get(row['status'], '暂时无法继续'), chart, goal, condition,
        bool(spec.get('action')), row['base_points'], feedback,
        bool(known_goal and chart.name and chart.difficulty and chart.stars
             and (spec.get('behavior_category') or spec['category']) not in ('replay', 'discovery')), copy.LEVELS[level(spec)],
        started=row.get('accepted_at') is not None, reward_opportunity=row.get('reward_opportunity', False),
        group=group, group_size=row.get('goals', 0), progress_label=PROGRESS.get(progress.get('state'), ''),
        measurement=_measurement(spec, progress), weekly_reward=REWARD.get(progress.get('reward'), ''))


def _record_chart(row, catalog):
    spec = row.get('practice_spec')
    if not spec:
        return None
    spec = json.loads(spec) if isinstance(spec, str) else spec
    return catalog.get(spec.get('chart'), ChartDisplay()) if isinstance(spec, dict) else None


def _reward(row, catalog):
    if row.get('tier'):
        prefix = '补上的阶段奖励' if row['kind'] == 'CompensationTier' else '阶段奖励'
        label = prefix + ' · ' + copy.stage_name(row['tier'])
    elif row['kind'] == 'PracticeReward':
        label = '实际游玩 · 本周奖励机会已计入'
        for target, spec in row.get('goals', ()):
            label += f'\n练习 {target} · 已达成目标 · ' + _goal(spec)[0]
    elif row.get('mission_id'):
        label = '补记的练习成长' if row['kind'] == 'CompensationMission' else '练习成长'
    elif row.get('bond'):
        label = '羁绊成长'
    else:
        label = '成长收获'
    return RewardDisplay(_day(row['at']), label, row.get('raw', 0), row.get('exp', 0),
                         row.get('sand', 0), row.get('bond', 0), _record_chart(row, catalog))


def _history(row, catalog):
    if 'credited_event' in row:
        kind = row['kind']
        if kind == 'goal':
            label = f"练习 {row['target_id']} · 已达成目标 · " + _goal(row['practice_spec'])[0]
        elif kind == 'play':
            label = '已核验实际游玩'
        else:
            label = {'growth-pb': '个人最佳成绩提升', 'growth-flag': '成绩徽章提升',
                     'growth-crown': '皇冠提升'}.get(kind, '已记录成长')
        if row.get('slot') is not None:
            label += ' · 本周奖励机会已计入'
            if row['id'] == row['credited_event']:
                label += f" · 成长值 +{row['growth']}"
        elif row['credited_event'] is not None:
            label += ' · 本周额度已满'
        else:
            label += ' · 本周奖励机会尚未计入'
    else:
        label = copy.EVENTS.get(row['kind'], '成长记录已更新。')
    date = _day(row['at'])
    if row.get('interval_start') is not None and row.get('occurred_at') is None:
        lower = _day(row['interval_start'])
        if lower != date:
            date = lower + ' 至 ' + date
    return HistoryDisplay(date, label, _record_chart(row, catalog))


def project(command, data, catalog):
    """No raw title, goal, reason, event name, status or identity is forwarded."""
    p, c = data['profile'], data['cycle']
    profile = ProfileDisplay(p['level'], p['exp'], p['level_progress'], p['level_needed'], data.get('available_sand', p['sand']),
        p['bond_level'], p['bond'], p['bond_progress'], p['bond_needed'])
    available = {'full': 5, 'limited': 4}.get(c['cycle_quality'], 0)
    week = WeekDisplay(_day(c['start']), _day(c['end'] - 1), c['normalized_growth'], c['paid_tiers'], available,
        {'open': '本周进行中', 'grace': '本周已结束，仍可补记完成的练习',
         'closed': '本周已结束，成长记录已保存'}.get(c['status'], '本周计划'))
    notice = data['notice']
    if not isinstance(notice, Notice):
        raise TypeError('business notice must be a Notice DTO')
    focus, intensity = data.get('preferences', ('均衡', '均衡'))
    groups = {}
    return ScreenDisplay(copy.PAGES.get(command.page_name, 'help'), command.page, notice.replacement_number or command.number,
        profile, week, tuple(_practice(row, catalog, groups.setdefault(row['spec']['chart'], row['id'])) for row in data['missions']),
        tuple(_reward(row, catalog) for row in data['rewards']),
        tuple(_history(row, catalog) for row in data['history']),
        data['rewards_total'], data['history_total'], NoticeDisplay(notice.code, notice.reason, notice.completed),
        focus if focus in CONFIG['focus'] else '均衡', intensity if intensity in CONFIG['intensities'] else '均衡',
        0, command.preference is not None,
        project_collection(data, catalog), project_legacy(data),
        data.get('continuous', False), data.get('opportunities_used', 0), data.get('opportunities_limit', 12), data.get('practice_total', 0))
