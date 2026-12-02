"""Contextual player controls, built only from display DTOs."""
from . import copy
from .models import ScreenDisplay

PRACTICE_PAGE_SIZE = 3

HOME = (('查看本周练习', 'makina 任务'), ('查看本周计划', 'makina 周计划'),
        ('查看本周委托', 'makina 委托'), ('核验进度', 'makina 结算'),
        ('查看成长记录', 'makina 历史'), ('成长档案', 'makina 成长'),
        ('查看羁绊', 'makina 羁绊'), ('查看奖励', 'makina 奖励'), ('返回主页', 'makina'))


def listed_practices(screen):
    return tuple(row for row in screen.practices if row.status != copy.STATUS['replaced'] and
                 (screen.page != 'commissions' or row.category == copy.TRACKS['commission']))


def practice_page(screen):
    start = (screen.page_index - 1) * PRACTICE_PAGE_SIZE
    return listed_practices(screen)[start:start + PRACTICE_PAGE_SIZE]


def controls_for(screen):
    if not isinstance(screen, ScreenDisplay):
        raise TypeError('Makina controls require a ScreenDisplay DTO')
    if screen.page in ('practices', 'commissions'):
        rows = listed_practices(screen)
        start = (screen.page_index - 1) * PRACTICE_PAGE_SIZE
        result = [(f'查看练习详情 {row.number}', f'makina 详情 {row.number}') for row in practice_page(screen)]
        command = '任务' if screen.page == 'practices' else '委托'
        if screen.page_index > 1:
            result.append(('上一页', f'makina {command} {screen.page_index - 1}'))
        if start + PRACTICE_PAGE_SIZE < len(rows):
            result.append(('下一页', f'makina {command} {screen.page_index + 1}'))
        return tuple(result) + (('查看本周计划', 'makina 周计划'), ('返回主页', 'makina'))
    if screen.page in ('detail', 'accept', 'abandon'):
        row = next((row for row in screen.practices if row.number == screen.selected_practice), None)
        result = []
        if row and row.status == copy.STATUS['offered']:
            result.append(('接受练习', f'makina 接受 {row.number}'))
        elif row and row.status == copy.STATUS['accepted']:
            result.append(('核验进度', 'makina 结算'))
        if row and row.status in (copy.STATUS['offered'], copy.STATUS['accepted']):
            result.append(('放弃练习', f'makina 放弃 {row.number}'))
        return tuple(result) + (('查看本周练习', 'makina 任务'), ('查看本周计划', 'makina 周计划'),
                                ('查看成长记录', 'makina 历史'), ('返回主页', 'makina'))
    return HOME
