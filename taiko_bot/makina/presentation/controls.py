"""Contextual player controls, built only from display DTOs."""
from ..adaptive import CONFIG
from . import collection, copy
from .models import ScreenDisplay

PRACTICE_PAGE_SIZE = 3

HOME = (('查看本周练习', 'makina 任务'), ('查看本周计划', 'makina 周计划'),
        ('查看本周委托', 'makina 委托'), ('核验进度', 'makina 结算'),
        ('查看成长记录', 'makina 历史'), ('成长档案', 'makina 成长'),
        ('练习偏好', 'makina 偏好'), ('查看羁绊', 'makina 羁绊'), ('查看奖励', 'makina 奖励'), ('返回主页', 'makina'))


def listed_practices(screen):
    if screen.continuous:
        return screen.practices
    rows = sorted(screen.practices, key=lambda row: tuple(copy.LEVELS.values()).index(row.level))
    return tuple(row for row in rows if row.status not in (copy.STATUS['replaced'], copy.STATUS['invalid']) and
                 (screen.page != 'commissions' or screen.continuous or row.category == copy.TRACKS['commission']))


def practice_page(screen):
    rows = listed_practices(screen)
    if screen.continuous or screen.page == 'practices':
        return rows
    start = (screen.page_index - 1) * PRACTICE_PAGE_SIZE
    return rows[start:start + PRACTICE_PAGE_SIZE]


def controls_for(screen):
    if not isinstance(screen, ScreenDisplay):
        raise TypeError('Makina controls require a ScreenDisplay DTO')
    if screen.page == 'home':
        return (HOME[0], ('共同成长', 'makina 共同成长'), ('太鼓履历', 'makina 履历'),
                collection.ACHIEVEMENTS, collection.BAG, collection.SHOP, collection.MEMORIES,
                HOME[1], HOME[3], HOME[6])
    if screen.page == 'preferences':
        return (('练习方向', 'makina 方向'), ('任务强度', 'makina 强度'), ('返回主页', 'makina'))
    if screen.page in ('focus', 'intensity'):
        label, options = ('方向', CONFIG['focus']) if screen.page == 'focus' else ('强度', CONFIG['intensities'])
        return tuple((v, f'makina {label} {v}') for v in options) + (
            ('练习偏好', 'makina 偏好'), ('查看本周练习', 'makina 任务'), ('返回主页', 'makina'))
    if screen.page in ('practices', 'practice_buttons'):
        rows = listed_practices(screen)
        # Keep every detail one button away within the existing ten-button keyboard.
        size = 8 if len(rows) <= 8 else 7
        last = max(1, (len(rows) + size - 1) // size)
        group = min(screen.page_index, last)
        start = (group - 1) * size
        buttons = [(f'查看练习详情 {r.number}', f'makina 详情 {r.number}') for r in rows[start:start + size]]
        if group > 1:
            buttons.append(('上一组详情', f'makina 选择练习 {group - 1}'))
        if group < last:
            buttons.append(('更多练习详情', f'makina 选择练习 {group + 1}'))
        if len(buttons) < 9:
            buttons.append(('查看本周计划', 'makina 周计划'))
        return tuple(buttons) + (('返回主页', 'makina'),)
    if screen.page == 'commissions':
        rows = listed_practices(screen)
        start = (screen.page_index - 1) * PRACTICE_PAGE_SIZE
        result = [(f'查看练习详情 {row.number}', f'makina 详情 {row.number}') for row in practice_page(screen)]
        command = '委托'
        if screen.page_index > 1:
            result.append(('上一页', f'makina {command} {screen.page_index - 1}'))
        if start + PRACTICE_PAGE_SIZE < len(rows):
            result.append(('下一页', f'makina {command} {screen.page_index + 1}'))
        return tuple(result) + (('查看本周计划', 'makina 周计划'), ('返回主页', 'makina'))
    if screen.page in ('detail', 'accept', 'abandon', 'replace'):
        row = next((row for row in screen.practices if row.number == screen.selected_practice), None)
        result = []
        if row and screen.page == 'replace':
            result.append(('查看练习详情', f'makina 详情 {row.number}'))
        # A practice starts when it is issued, so there is nothing to accept.
        if row and row.status in (copy.STATUS['offered'], copy.STATUS['accepted']):
            result.append(('核验进度', 'makina 结算'))
        if row and row.status in (copy.STATUS['offered'], copy.STATUS['accepted']):
            result.append(('放弃练习', f'makina 放弃 {row.number}'))
        if row and row.status in (copy.STATUS['offered'], copy.STATUS['abandoned']):
            result.append(('替换练习', f'makina 替换 {row.number}'))
        return tuple(result) + (('查看本周练习', 'makina 任务'), ('查看本周计划', 'makina 周计划'),
                                ('查看成长记录', 'makina 历史'), ('返回主页', 'makina'))
    return HOME
