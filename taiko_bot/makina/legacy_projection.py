"""Whitelist Legacy aggregates into human-readable, identity-free display data."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collection_catalog import BY_ID
from .legacy_catalog import MILESTONES
from .presentation.models import LegacyDisplay, LegacyMetricDisplay, LegacyMilestoneDisplay


METRICS = (
    ('charts', '有成绩记录的谱面', '成绩收藏', '张'),
    ('songs', '涉及歌曲', '曲目收藏', '首'),
    ('clear', '通关收藏 · CLEAR', '通关收藏', '张'),
    ('fc', '全连收藏 · FC', '全连收藏', '张'),
    ('df', '全良收藏 · DF', '全良收藏', '张'),
)
ORIGINS = {
    'first_makina_observation': '开始与真希奈同行时已拥有',
    'makina_first_publication': '开始与真希奈同行时已拥有',
    'r1_3_adoption': '从本次开始记录履历',
}
SOURCES = {'wahlap': '国服成绩', 'hiroba': '广场成绩', 'manual': '手动导入的记录（覆盖范围未核实）'}


def _date(value):
    if type(value) is not int or value < 0:
        return '时间暂时无法核实'
    try:
        return datetime.fromtimestamp(value, ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M')
    except (ValueError, OverflowError, OSError):
        return '时间暂时无法核实'


def _value(snapshot, key):
    value = snapshot.get('metrics', {}).get(key)
    coverage = snapshot.get('coverage', {}).get(key)
    if type(value) is not int or value < 0 or coverage not in ('complete', 'lower_bound'):
        return None, 'unavailable'
    return value, coverage


def _metrics(snapshot):
    result = []
    for key, label, _, unit in METRICS:
        value, coverage = _value(snapshot, key)
        if coverage == 'complete':
            text, note = f'{value:,} {unit}', ''  # a complete count needs no caveat
        elif coverage == 'lower_bound':
            text, note = f'至少 {value:,} {unit}', '早期记录可能不全'
        else:
            text, note = '暂时无法核实', '缺失记录不代表未游玩或未获得皇冠'
        result.append(LegacyMetricDisplay(label, text, note))
    return tuple(result)


def project_legacy(data):
    state = data.get('legacy') or {}
    latest = state.get('latest') or {}
    baseline = state.get('baseline') or {}
    attained = {row['id'] for row in state.get('milestones', ()) if row.get('unlocked') is True}
    definitions = {key: (family, unit) for key, _, family, unit in METRICS}
    milestones = []
    for row in MILESTONES:
        family, unit = definitions[row.metric]
        value, coverage = _value(latest, row.metric)
        done = row.id in attained
        if done:
            status = '已达成 · 永久保留'
        elif coverage == 'complete':
            status = f'还差 {max(0, row.threshold - value):,} {unit}'
        elif coverage == 'lower_bound':
            status = f'至少 {value:,} {unit}，早期记录可能不全'
        else:
            status = '暂时无法核实'
        title = BY_ID[row.item_id].name if row.item_id in BY_ID else ''
        milestones.append(LegacyMilestoneDisplay(family, row.name, f'{row.threshold:,} {unit}', status, done, title))
    announcement = ''
    if state.get('new_milestones'):
        announcement = ('根据已经核实的太鼓成绩，为你整理好了此前的收藏履历。'
                        if state.get('adopted') else '太鼓履历有新的永久里程碑，已经为你记下了。')
        if state['new_milestones'] > 1:
            announcement += f"共 {state['new_milestones']} 项「makina 履历成就」"
    comparison = ('履历起点会永久保留；当前数量不代表历史游玩次数。' if state.get('comparable') else
                  '当前数据来源或覆盖范围与起点不同，分别展示，不计算增长差额。')
    source = SOURCES.get(latest.get('source'), '来源暂时无法核实（仅展示可确认记录）')
    if latest.get('authoritative') is False:
        source += ' · 来源一致性未核实'
    # An attained milestone is worth its page even when the current scores cannot be read.
    unread = not attained and all(_value(latest, key)[0] is None for key, *_ in METRICS)
    return LegacyDisplay(
        ORIGINS.get(state.get('baseline_kind'), ORIGINS['r1_3_adoption']),
        _date(state.get('baseline_at')), _date(latest.get('observed_at')),
        source,
        comparison, _metrics(latest), _metrics(baseline), tuple(milestones), announcement,
        ('更新hiroba' if latest.get('source') == 'hiroba' else 'taikoupdate') if unread else '')
