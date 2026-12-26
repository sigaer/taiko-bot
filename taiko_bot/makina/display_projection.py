"""One-way conversion from business read models to whitelisted display DTOs."""
from collections.abc import Mapping
from datetime import datetime
import json
import re
from zoneinfo import ZoneInfo
from taiko_bot.practice_status import label as standing

from .collection_catalog import ACHIEVEMENTS
from .collection_projection import project_collection
from . import companion_projection, features
from .legacy_projection import project_legacy
from taiko_bot import goal_levels
from .adaptive import CONFIG
from .goal_rewards import counts, level, table
from .notices import Notice
from .reason_codes import ReasonCode, reason_code
from .release_calendar import ANCHOR
from .presentation import copy
from .presentation.models import (BonusDisplay, ChartDisplay, HistoryDisplay, NoticeDisplay, PracticeDisplay, ProfileDisplay,
                     RewardDisplay, ScreenDisplay, WeekDisplay)
from .presentation.safety import safe_name
from .presentation.theme import ThemeDisplay

ZONE = ZoneInfo('Asia/Shanghai')
BADGES = {2: '白粹', 3: '铜粹', 4: '银粹', 5: '金雅', 6: '粉雅', 7: '紫雅', 8: '极'}
DIRECTIONS = {'train_complex': '复合', 'train_stamina': '体力', 'train_burst': '爆发',
              'train_accuracy_power': '精度', 'train_accuracy': '精度', 'train_speed': '手速',
              'train_rhythm': '节奏', 'train_high_speed_processing': '高速处理'}


NAME_LIMIT = 32
STAGE_NAMES = {stage.id: stage.name for stage in ACHIEVEMENTS}


def player_name(current):
    """The in-game name the score pictures show, so pictures in one chat can be told apart.

    Empty when the scores carry none or the name would trip the visible-copy guard.
    """
    profile = current.get('profile') if isinstance(current, Mapping) else None
    if not isinstance(profile, Mapping):
        return ''
    costume = profile.get('gameCostume')
    name = (costume.get('mydon_name') if isinstance(costume, Mapping) else None) or profile.get('mydon_name')
    if not isinstance(name, str):
        return ''
    return safe_name(re.sub(r'[\x00-\x1f\x7f]', ' ', name))[:NAME_LIMIT].strip()


def _day(value):
    return datetime.fromtimestamp(value, ZONE).strftime('%m-%d')


def _goal(spec):
    category = spec.get('behavior_category') or spec['category']
    predicate = spec.get('predicate') or {}
    rule = predicate.get('lifecycle') or {}
    if (spec.get('action') or {}).get('kind') == 'explore_chart':
        return '游玩一次基础练习谱面', '游玩这张谱面一次并更新成绩后，进度会自动更新。', True
    if category == 'replay':
        return '再游玩一次这张谱面', '再游玩一次并更新成绩后，进度会自动更新。', True
    if category == 'discovery':
        return '初次游玩这张谱面', '首次游玩这张谱面并更新成绩后，进度会自动更新。', True
    if category == 'specialist':
        action = spec.get('action') or {}
        direction = DIRECTIONS.get(action.get('kind'))
        label = f'完成{direction}专项练习' if direction else '完成专项练习'
        stage = {s: s for s in ('巩固', '进阶', '挑战', '突破')}.get(action.get('trainingStage'))
        if stage:
            label += ' · ' + stage
        return label, '游玩这张谱面一次并更新成绩后，进度会自动更新。', bool(direction and stage)
    target = rule.get('threshold')
    if category == 'score_growth' and rule.get('field') == 'high_score' and type(target) is int and target > 0:
        return f'将个人最佳成绩提升到 {target:,} 分', copy.CONTINUOUS_HINT, True
    if category == 'score_growth' and rule.get('field') == 'best_score_rank' and type(target) is int and target in BADGES:
        return f'将成绩等级提升到{BADGES[target]}', copy.CONTINUOUS_HINT, True
    if category == 'crown':
        goal = {'clear_cnt': '通关皇冠', 'full_combo_cnt': '全连皇冠',
                'dondaful_combo_cnt': '全良皇冠'}.get(rule.get('field'))
        if goal and type(target) is int and target == 1:
            return f'获得{goal}', copy.CONTINUOUS_HINT, True
    return '练习目标暂时无法显示', '先查看其他练习，稍后再来看看这项目标。', False


def _measurement(spec, progress):
    value = progress.get('current')
    module = (spec.get('predicate') or {}).get('module')
    if type(value) is int:
        if module == 'pb':
            return f'当前最佳 {value:,} 分'
        if module == 'flag':
            return '当前徽章 · ' + ({0: '无徽章', 1: '无徽章', **BADGES}.get(value, '暂未读到'))
        if module == 'crown' and 0 <= value <= 3:
            return '当前皇冠 · ' + ('无皇冠', '通关', '全连', '全良')[value]
    return ''


def _bonus(data):
    bonus = data.get('goal_bonus')
    if not bonus:
        return None
    rules = bonus['rules']
    return BonusDisplay(tuple((copy.LEVELS[name], rules['levels'][name]['pass'], rules['levels'][name]['gold'])
                              for name in goal_levels.LEVELS),
                        tuple(companion_projection.extra(bonus, key, name, condition, amount)
                              for key, name, condition, amount in rules['extras']), bonus['earned'], rules['cap'])


def _gold_condition(spec):
    """A task page may lack a current score. Show both specialist cases then."""
    behavior = spec.get('behavior_category') or spec['category']
    action = spec.get('action') or {}
    if behavior == 'discovery':
        return companion_projection.CROWN_GOLD['clear']
    if behavior == 'crown':
        return companion_projection.CROWN_GOLD.get(action.get('kind'), '')
    if behavior == 'specialist':
        return '刷新最佳；第一次打这张谱，要拿到金雅以上'
    if action.get('module') == 'flag':
        badge = BADGES.get((action.get('lifecycle') or {}).get('threshold'))
        line = goal_levels.gold_score(action)
        if badge and line:
            return f'{badge}以上，且达到 {line:,} 分'
    return goal_levels.gold_condition(action)


def _goal_reward(spec, week):
    """(gold condition, reward line) of an open goal in the week being shown."""
    if not counts(spec):
        return '', ''
    condition = _gold_condition(spec)
    rules = table(week)
    amounts = rules['levels'][level(spec)] if rules else None
    return (f'{copy.GOLD} · {condition}' if condition else '',
            f"累计奖励 · 达成 +{amounts['pass']}，{copy.GOLD} +{amounts['gold']}" if amounts else '')


def _practice(row, catalog, group=0, week=0):
    spec = row['spec']
    chart = catalog.get(spec['chart'], ChartDisplay())
    goal, condition, known_goal = _goal(spec)
    feedback = reason_code(row.get('reason'))
    if feedback == ReasonCode.VERIFIED and row['status'] != 'completed':
        feedback = ReasonCode.COUNTER_UNKNOWN
    progress = row.get('progress') or {}
    reference = ''
    if progress.get('display_only') or progress.get('state') == 'invalid':
        gold, reward = '', ''
        goal = '原目标 · ' + goal
        reference = '「仅供参考」表示无法核验原记录，不结算目标奖励。'
        if progress.get('state') == 'invalid':
            reference = '已失效的目标不结算目标奖励。'
        if week >= ANCHOR:
            reference += '\n有效的新游玩仍可计入基础成长。'
        condition = reference
    else:
        gold, reward = _goal_reward(spec, week)
    # The same standing the recommendation sheet prints, from the same fact.
    progress_label = standing(spec.get('action') or {}, progress) if progress else ''
    return PracticeDisplay(row['id'], copy.TRACKS.get(spec['category'], '本周练习'),
        copy.STATUS.get(row['status'], '暂时无法继续'), chart, goal, condition,
        bool(spec.get('action')), feedback,
        bool(not reference and known_goal and chart.name and chart.difficulty and chart.stars
             and (spec.get('behavior_category') or spec['category']) not in ('replay', 'discovery')), copy.LEVELS[level(spec)],
        started=row.get('accepted_at') is not None,
        group=group, group_size=row.get('goals', 0), progress_label=progress_label,
        measurement=_measurement(spec, progress), gold=gold, reward=reward, reference_note=reference)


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
        origin = row.get('practice_spec') or {}
        if isinstance(origin, str):
            origin = json.loads(origin)
        label = '自主练习 · 基础成长' if origin.get('origin') == 'self' else '游玩奖励'
        for _, spec in row.get('goals', ()):
            if counts(spec):
                label += '\n已达成目标 · ' + _goal(spec)[0]
    elif row['kind'] == 'GoalReward':
        label = f"{copy.LEVELS[row['level']]}目标 · " + (copy.GOLD if row['grade'] == 'gold' else '达成')
        spec = row.get('practice_spec')
        if spec:
            label += '\n' + _goal(json.loads(spec) if isinstance(spec, str) else spec)[0]
    elif row['kind'] == 'WeeklyExtra':
        label = '本周加成 · ' + row['extra']
    elif row.get('mission_id'):
        label = '补记的练习成长' if row['kind'] == 'CompensationMission' else '练习成长'
    elif row.get('bond'):
        label = '羁绊成长'
    else:
        label = '成长收获'
    return RewardDisplay(_day(row['at']), label, row.get('raw', 0), row.get('exp', 0),
                         row.get('sand', 0), row.get('bond', 0), _record_chart(row, catalog))


def _event(row, current_week):
    """What happened, by name where the row carries one."""
    kind = row['kind']
    if kind == 'GoalReward' and row.get('level') in copy.LEVELS:
        return f"{copy.LEVELS[row['level']]}目标 · " + (copy.GOLD if row['grade'] == 'gold' else '达成')
    if kind == 'WeeklyExtra' and row.get('extra'):
        # An old week's bonus and this week's can both be credited on the same day.
        week = row['week']
        label = '本周' if week == current_week else datetime.fromtimestamp(week, ZONE).strftime('%Y.%m.%d 当周')
        return label + '加成 · ' + row['extra']
    if kind in ('WeeklyTier', 'CompensationTier') and row.get('tier'):
        return ('补上的阶段奖励' if kind == 'CompensationTier' else '阶段奖励') + ' · ' + copy.stage_name(row['tier'])
    if kind in ('AchievementUnlocked', 'LegacyAchievement') and row.get('achievement') in STAGE_NAMES:
        return '解锁成就 · ' + STAGE_NAMES[row['achievement']]
    return {'WeeklyTier': '到达了新的成长阶段。', 'CompensationTier': '到达了新的成长阶段。',
            'WeeklyBond': '羁绊又近了一些。', 'CompensationBond': '羁绊又近了一些。',
            'CompensationMission': '完成了一项练习。'}.get(kind) or copy.EVENTS.get(kind, '练习记录已更新。')


def _history(row, catalog, current_week, *, revised=False):
    if 'credited_event' in row:
        kind = row['kind']
        if kind == 'goal':
            label = '已达成目标 · ' + _goal(row['practice_spec'])[0]
        elif kind == 'gold':
            label = copy.GOLD + ' · ' + _goal(row['practice_spec'])[0]
        elif kind == 'play':
            if (row.get('practice_spec') or {}).get('origin') == 'self':
                label = '自主练习'
                if row['id'] == row['credited_event'] and row['slot'] is None:
                    label += ' · 名额已满，仍记下这次练习'
                elif row['id'] == row['credited_event']:
                    label += ' · 已使用本周名额' if revised else f" · 基础成长 +{row['growth']}"
                elif row['slot'] is not None:
                    label += ' · 本周这张谱面已计入'
            else:
                label = '游玩记录'
        else:
            label = {'growth-pb': '个人最佳成绩提升', 'growth-flag': '成绩徽章提升',
                     'growth-crown': '皇冠提升'}.get(kind, '已记录成长')
    else:
        label = _event(row, current_week)
    date = _day(row['at'])
    if row.get('interval_start') is not None and row.get('occurred_at') is None:
        lower = _day(row['interval_start'])
        if lower != date:
            date = lower + ' 至 ' + date
    return HistoryDisplay(date, label, _record_chart(row, catalog), row.get('exp', 0), row.get('sand', 0), row.get('bond', 0))


def project(command, data, catalog):
    """No raw title, goal, reason, event name, status or identity is forwarded."""
    p, c = data['profile'], data['cycle']
    profile = ProfileDisplay(p['level'], p['exp'], p['level_progress'], p['level_needed'], data.get('available_sand', p['sand']),
        p['bond_level'], p['bond'], p['bond_progress'], p['bond_needed'])
    available = {'full': 5, 'limited': 4}.get(c['cycle_quality'], 0)
    verified = data.get('verified_charts')
    week = WeekDisplay(_day(c['start']), _day(c['end'] - 1), c['normalized_growth'], c['paid_tiers'], available,
        {'open': '本周进行中', 'grace': '本周已结束，仍可补记完成的练习',
         'closed': '本周已结束，成长记录已保存'}.get(c['status'], '本周计划'),
        verified if verified != data.get('opportunities_used') else None)
    notice = data['notice']
    if not isinstance(notice, Notice):
        raise TypeError('business notice must be a Notice DTO')
    focus, intensity = data.get('preferences', ('均衡', '均衡'))
    groups = {}
    module = features.owner(command.page_name)
    slug = features.slugs().get(command.page_name) or copy.PAGES.get(command.page_name, 'help')
    feature = module.project(data['feature'], data, catalog) if module and 'feature' in data else None
    return ScreenDisplay(slug, command.page, command.number,
        profile, week, tuple(_practice(row, catalog, groups.setdefault(row['spec']['chart'], row['id']), c['start']) for row in data['missions']),
        tuple(_reward(row, catalog) for row in data['rewards']),
        tuple(_history(row, catalog, c['start'], revised=verified is not None) for row in data['history']),
        data['rewards_total'], data['history_total'],
        NoticeDisplay(notice.code, notice.reason, notice.completed, data.get('multiple_plays', False)),
        focus if focus in CONFIG['focus'] else '均衡', copy.intensity(intensity if intensity in CONFIG['intensities'] else '均衡'),
        command.verb in ('focus', 'intensity'),
        project_collection(data, catalog), project_legacy(data),
        data.get('continuous', False), data.get('opportunities_used', 0), data.get('opportunities_limit', 12), data.get('practice_total', 0),
        _bonus(data), companion_projection.project(data.get('companion'), copy.PAGES.get(command.page_name),
                                                   catalog, BADGES, DIRECTIONS), feature,
        tuple((hint.text, hint.label, hint.command) for hint in data.get('hints', ())),
        data.get('theme', ThemeDisplay()))
