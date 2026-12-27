"""Contextual player controls, built only from display DTOs."""
from ..adaptive import CONFIG
from . import collection, copy
from .models import ScreenDisplay

PRACTICE_PAGE_SIZE = 3
MAX_GROWTH = '练习照常记录。回看礼物，发「makina 成长礼物」。'

HOME = (('查看本周练习', 'makina 任务'), ('查看本周计划', 'makina 周计划'),
        ('查看本周委托', 'makina 委托'), ('刷新进度', 'makina 结算'),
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
    if screen.page == 'growth' and screen.profile.needed is None:
        return (('成长礼物', 'makina 成长礼物'), ('我的衣橱', 'makina 衣橱'), collection.PERSONAL,
                ('下次清单', 'makina 清单'), ('查看羁绊', 'makina 羁绊'), collection.HOME)
    if screen.page == 'home':
        return (HOME[0], ('共同成长', 'makina 共同成长'), ('太鼓履历', 'makina 履历'),
                collection.ACHIEVEMENTS, collection.BAG, collection.SHOP, collection.MEMORIES,
                HOME[1], HOME[6], ('练习强度', 'makina 强度'))
    if screen.page == 'preferences':
        return (('练习方向', 'makina 方向'), ('任务强度', 'makina 强度'), ('返回主页', 'makina'))
    if screen.page in ('focus', 'intensity'):
        label, options = ('方向', CONFIG['focus']) if screen.page == 'focus' else ('强度', CONFIG['intensities'])
        current = screen.focus if screen.page == 'focus' else screen.intensity
        if screen.page == 'intensity':
            options = map(copy.intensity, options)
        return tuple((v + ('（已选）' if v == current else ''), f'makina {label} {v}') for v in options) + (
            ('练习偏好', 'makina 偏好'), ('查看本周练习', 'makina 任务'), ('返回主页', 'makina'))
    if screen.page in ('history', 'rewards'):
        name, total = ('历史', screen.history_total) if screen.page == 'history' else ('奖励', screen.rewards_total)
        last = max(1, -(-total // 6))
        nav = [('上一页', f'makina {name} {min(screen.page_index - 1, last)}')] if screen.page_index > 1 else []
        if screen.page_index < last:
            nav.append(('下一页', f'makina {name} {screen.page_index + 1}'))
        if nav:
            return (*nav, *(row for row in HOME if row[1] not in ('makina ' + name, 'makina 委托')))
    if screen.page == 'practices':
        return (('查看本周计划', 'makina 周计划'), ('返回主页', 'makina'))
    if screen.page == 'commissions':
        total = len(listed_practices(screen))
        result = []
        if screen.page_index > 1:
            result.append(('上一页', f'makina 委托 {screen.page_index - 1}'))
        if screen.page_index * PRACTICE_PAGE_SIZE < total:
            result.append(('下一页', f'makina 委托 {screen.page_index + 1}'))
        return tuple(result) + (('查看本周计划', 'makina 周计划'), ('返回主页', 'makina'))
    here = {'growth': 'makina 成长', 'history': 'makina 历史', 'rewards': 'makina 奖励'}.get(screen.page)
    return tuple(row for row in HOME if row[1] != here)
