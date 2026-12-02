"""Contextual player controls, built only from display DTOs."""
from . import copy
from .models import ScreenDisplay

HOME = (('查看本周计划', '真希奈 周计划'), ('查看练习详情', '真希奈 任务'),
        ('核验进度', '真希奈 结算'), ('查看成长记录', '真希奈 历史'),
        ('成长档案', '真希奈 成长'), ('查看羁绊', '真希奈 羁绊'),
        ('查看奖励', '真希奈 奖励'), ('返回主页', '我的Makina'))


def listed_practices(screen):
    return tuple(row for row in screen.practices if row.status != copy.STATUS['replaced'] and
                 (screen.page != 'commissions' or row.category == copy.TRACKS['commission']))


def controls_for(screen):
    if not isinstance(screen, ScreenDisplay):
        raise TypeError('Makina controls require a ScreenDisplay DTO')
    if screen.page in ('practices', 'commissions'):
        rows = listed_practices(screen)
        start = (screen.page_index - 1) * 6
        result = [(f'查看练习详情 {row.number}', f'真希奈 详情 {row.number}') for row in rows[start:start + 6]]
        command = '任务' if screen.page == 'practices' else '委托'
        if screen.page_index > 1:
            result.append(('上一页', f'真希奈 {command} {screen.page_index - 1}'))
        if start + 6 < len(rows):
            result.append(('下一页', f'真希奈 {command} {screen.page_index + 1}'))
        return tuple(result) + (('查看本周计划', '真希奈 周计划'), ('返回主页', '我的Makina'))
    if screen.page in ('detail', 'accept', 'abandon'):
        row = next((row for row in screen.practices if row.number == screen.selected_practice), None)
        result = []
        if row and row.status == copy.STATUS['offered']:
            result.append(('接受练习', f'真希奈 接受 {row.number}'))
        elif row and row.status == copy.STATUS['accepted']:
            result.append(('核验进度', '真希奈 结算'))
        if row and row.status in (copy.STATUS['offered'], copy.STATUS['accepted']):
            result.append(('放弃练习', f'真希奈 放弃 {row.number}'))
        return tuple(result) + (('查看本周计划', '真希奈 周计划'),
                                ('查看成长记录', '真希奈 历史'), ('返回主页', '我的Makina'))
    return HOME
