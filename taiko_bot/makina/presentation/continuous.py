"""Continuous goals and independent weekly allowance using the shared card layout."""
from dataclasses import replace

from taiko_bot.practice_status import REACHED

from ..reason_codes import NoticeCode
from . import copy
from .controls import PRACTICE_PAGE_SIZE, controls_for
from .models import Card, Panel, RenderedReply
from .safety import check_visible

NOTE = copy.CONTINUOUS_NOTE
NAV = (('查看持续练习', 'makina 任务'), ('返回主页', 'makina'))
PREFERENCE_PAGES = ('preferences', 'focus', 'intensity')


def _labels(text):
    for old, new in (('本周练习', '持续练习'), ('本周计划', '本周成长'), ('本周委托', '持续练习'),
                     ('任务强度', '练习强度')):
        text = text.replace(old, new)
    return text.replace('持续练习记录', '本周练习记录')


def budget_line(screen):
    return (f'本周奖励机会 {screen.opportunities_used}/{screen.opportunities_limit} · '
            f'剩余 {max(0, screen.opportunities_limit-screen.opportunities_used)} 次')


def _standing(row):
    return row.status if row.status == copy.STATUS['abandoned'] else row.progress_label or row.status


SECTIONS = {
    'practices': ('当前推荐', '任务'), 'commissions': ('当前推荐', '任务'),
    'practice_buttons': ('当前推荐', '任务'), 'pinned': ('长期关注', '长期关注'),
    'archived_practices': ('历史练习', '历史练习'),
}


def _pages(command, screen, total, size):
    nav = []
    if screen.page_index > 1:
        nav.append(('上一页', f'makina {command} {screen.page_index-1}'))
    if screen.page_index * size < total:
        nav.append(('下一页', f'makina {command} {screen.page_index+1}'))
    return nav


def _chart_cards(screen):
    title, command = SECTIONS[screen.page]
    groups = {}
    for row in screen.practices:
        groups.setdefault(row.group or row.number, []).append(row)
    panels, controls = [], []
    for goals in groups.values():
        head = goals[0]
        lines = []
        for row in goals:
            identifier = f' · 练习 {row.number}' if row.number > 0 else ''
            lines.append(f'{row.category}{identifier} · {_standing(row)}')
            lines.append(' · '.join(filter(None, (row.goal, row.measurement))))
        if head.group_size > len(goals):
            lines.append(f'另有 {head.group_size-len(goals)} 个目标，点「同谱目标」查看。')
        done = sum(row.progress_label == REACHED for row in goals)
        panels.append(Panel('', copy.chart_line(head.chart), '\n'.join(lines),
                            f'已达成 {done} 项' if done else '', bool(done)))
        selectable = next((r for r in goals if r.number > 0), None)
        if selectable:
            number = selectable.number
            if head.group_size > 1:
                controls.append((f'同谱目标 {number}', f'makina 同谱目标 {number}'))
            else:
                controls.append((f'查看练习详情 {number}', f'makina 详情 {number}'))
    if not panels:
        empty = copy.EMPTY_LISTS[screen.page if screen.page in copy.EMPTY_LISTS else 'practices']
        panels.append(Panel('', *empty) if not screen.practice_total else Panel('', '这一页没有练习'))
    controls += _pages(command, screen, screen.practice_total, PRACTICE_PAGE_SIZE)
    controls += [(name, 'makina '+cmd) for name, cmd in (('当前推荐','任务'), ('长期关注','长期关注'),
                 ('本周练习记录','本周练习记录'), ('历史练习','历史练习')) if cmd != command]
    controls.append(('返回主页','makina'))
    return Card('持续练习 · '+title, f'第 {screen.page_index} 页 · 共 {screen.practice_total} 张谱面', tuple(panels)), controls


def render(screen):
    from .render import _practice, _week, render as original
    budget = budget_line(screen)
    page, notice = screen.page, copy.notice_text(screen.notice)
    caption = ''
    scene, original_card = None, None
    if page in SECTIONS:
        original_card, controls = _chart_cards(screen)
        text = original_card.transcript()
    elif page == 'chart_goals':
        panels = tuple(Panel(f'练习 {row.number} · {row.category}', row.goal, row.measurement,
                             _standing(row), row.progress_label == REACHED)
                       for row in screen.practices)
        title = copy.chart_line(screen.practices[0].chart) if panels else '同谱目标'
        original_card = Card(title, f'同谱目标 · 第 {screen.page_index} 页', panels or (Panel('', '这一页没有目标'),))
        text = original_card.transcript()
        controls = [(f'查看练习详情 {row.number}', f'makina 详情 {row.number}') for row in screen.practices]
        controls += _pages(f'同谱目标 {screen.selected_practice}', screen, screen.practice_total, PRACTICE_PAGE_SIZE)
        controls += list(NAV)
    elif page == 'week_records':
        panels = tuple(Panel(row.date, copy.chart_line(row.chart) if row.chart else '练习记录', row.description)
                       for row in screen.history)
        original_card = Card('本周练习记录', '', panels or (Panel('', '本周尚无练习记录'),), timeline=True)
        text = original_card.transcript()
        controls = _pages('本周练习记录', screen, screen.history_total, 6) + list(NAV)
    elif page == 'week':
        text = '真希奈 · 本周成长\n' + _week(screen.week) + '\n' + budget + '\n' + NOTE + '\n' + copy.WEEK_RULE
        controls = NAV
    elif page in ('detail', 'accept', 'abandon', 'replace'):
        row = next((r for r in screen.practices if r.number == screen.selected_practice), None)
        if page == 'replace' and screen.notice.code == NoticeCode.EXCHANGE_EMPTY:
            notice = copy.CONTINUOUS_REPLACE
        if row:
            reached = row.progress_label == REACHED
            # A goal that is done or put down has nothing left to wait for.
            waiting = not reached and row.status in (copy.STATUS['offered'], copy.STATUS['accepted'])
            panel = Panel(f'练习 {row.number} · {row.category}', copy.chart_line(row.chart),
                          '\n'.join(filter(None, (row.goal, row.measurement, row.condition if waiting else ''))),
                          _standing(row), reached)
            original_card = Card('练习详情', '目标持续保留', (panel,))
            text = original_card.transcript()
        else:
            text = '没有找到这项持续练习。'
        if notice:
            text += '\n' + notice
        controls = [c for c in controls_for(screen) if not c[0].startswith('替换练习')]
        if row and row.status == copy.STATUS['offered']:
            controls.insert(0, ('固定到长期关注', f'makina 接受 {row.number}'))
    elif page in ('preferences', 'focus', 'intensity'):
        text = f'真希奈 · 练习偏好\n练习方向 · {screen.focus}　练习强度 · {screen.intensity}'
        text += '\n' + ('记下啦。' if screen.preference_saved else '') + copy.PREFERENCE_PENDING
        if page in ('focus', 'intensity'):
            text += '\n' + (copy.FOCUS_PROMPT if page == 'focus' else copy.INTENSITY_PROMPT)
        controls = controls_for(screen)
    elif page == 'settle':
        text = '练习进度\n' + notice
        if screen.practices:
            text += '\n' + '\n'.join(_practice(row) for row in screen.practices)
        controls = NAV
    else:
        reply = original(replace(screen, continuous=False))
        text, controls, caption = reply.text, reply.controls, reply.caption
        # The old settlement scene does not draw the independent allowance.
        scene = replace(reply.screen, continuous=True) if reply.screen is not None and page != 'settle' else None
        original_card = reply.card
        if page == 'home':
            # The legacy home card prints the stored preferences; nothing reads them yet.
            stale = f'\n练习方向 · {screen.focus}　任务强度 · {screen.intensity}'
            text = text.replace(stale, '')
            original_card = replace(original_card, panels=tuple(replace(p, body=p.body.replace(stale, ''))
                                                                 for p in original_card.panels))
            text += '\n' + budget
            # Opening the home page can settle new plays; say so instead of dropping the result.
            if screen.notice.code == NoticeCode.SETTLED and screen.notice.completed:
                text += '\n' + notice
                caption = '\n'.join(filter(None, (caption, notice)))
    # Preferences are stored but nothing reads them yet, so no page advertises the setting.
    controls = tuple(dict.fromkeys((_labels(label), command) for label, command in controls
                                  if not label.startswith('查看本周委托')
                                  and (label != '练习偏好' or page in PREFERENCE_PAGES)))
    text, caption = _labels(text), _labels(caption)
    if page in ('practices', 'practice_buttons', 'commissions', 'week', 'detail', 'accept', 'abandon', 'replace', 'settle',
                'preferences', 'focus', 'intensity'):
        additions = tuple(dict.fromkeys(filter(None, (screen.collection.announcement, screen.legacy.announcement))))
        text += ''.join('\n'+item for item in additions)
        caption = '\n'.join(additions)
    title, _, body = text.partition('\n')
    # Rendering precisely this DTO copy keeps the image and text fallback consistent.
    card = None if page in ('purchase_result', 'wear_result') else Card(title, '', (Panel('', '', body),))
    if original_card is not None:
        panels = tuple(replace(p, label=_labels(p.label), title=_labels(p.title), body=_labels(p.body))
                       for p in original_card.panels)
        if page == 'home':
            panels += (Panel('本周奖励', budget),)
        card = replace(original_card, title=_labels(original_card.title), subtitle=_labels(original_card.subtitle), panels=panels)
    check_visible(text, controls)
    check_visible(caption)
    return RenderedReply(text, controls, card, caption, scene)
