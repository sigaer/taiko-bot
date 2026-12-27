"""Continuous goals and independent weekly allowance using the shared card layout."""
from dataclasses import replace

from taiko_bot.practice_status import GOLDEN, REACHED

from ..reason_codes import NoticeCode
from . import copy
from .controls import PRACTICE_PAGE_SIZE, controls_for
from .models import Card, Panel, RenderedReply
from .safety import check_visible

NAV = (('自主练习', 'makina 自主练习'), copy.CURRENT_BUTTON, ('返回主页', 'makina'))


def _labels(text):
    for old, new in (('本周练习', '持续练习'), ('本周计划', '本周成长'), ('本周委托', '持续练习'),
                     ('任务强度', '练习强度')):
        text = text.replace(old, new)
    return text.replace('持续练习记录', '本周练习记录')


def budget_line(screen):
    return (f'本周奖励机会 {screen.opportunities_used}/{screen.opportunities_limit} · '
            f'剩余 {max(0, screen.opportunities_limit-screen.opportunities_used)} 次')


def corrected_allowance(week):
    if week.verified_charts is None:
        return ''
    return f'记录已更正。本周按 {week.verified_charts} 张有效谱面计算阶段进度。\n已用名额和已得奖励保留。'


def bonus_text(bonus):
    lines = [f'目标奖励 · 本周已得 {bonus.earned}，上限 {bonus.cap}，经验和星砂同额']
    lines += [f'{level}目标 · 达成 +{reached}　{copy.GOLD} +{gold}' for level, reached, gold in bonus.levels]
    lines.append('本周加成 · 经验和星砂同额')
    for e in bonus.extras:
        label = f'{e.name} +{e.amount}（' + ('已获得' if e.done else e.condition) + '）'
        progress = ' · ' + e.progress if e.progress else ''
        if e.hint and not e.done and e.hint != e.condition:
            progress += ' · ' + e.hint
        lines.append(label + progress)
    return '\n'.join(lines)


def _standing(row):
    if row.status == copy.STATUS['abandoned']:
        return row.status
    # Pinning is gone; a goal pinned earlier is simply still open.
    return row.progress_label or (copy.STATUS['offered'] if row.status == copy.STATUS['accepted'] else row.status)


SECTIONS = {
    'practices': ('当前推荐', '任务'), 'commissions': ('当前推荐', '任务'),
    'archived_practices': ('历史练习', '历史练习'),
}


def _pages(command, screen, total, size):
    nav = []
    if screen.page_index > 1:
        nav.append(('上一页', f'makina {command} {screen.page_index-1}'))
    if screen.page_index * size < total:
        nav.append(('下一页', f'makina {command} {screen.page_index+1}'))
    return nav


def practice_groups(screen):
    """Goals by chart. The ones still worth something lead their card."""
    groups = {}
    for row in screen.practices:
        groups.setdefault(row.group or row.number, []).append(row)
    return [sorted(rows, key=lambda row: (bool(row.reference_note), not rewarded(row))) for rows in groups.values()]


def rewarded(row):
    return bool(row.gold) and row.progress_label != GOLDEN


def practice_meta(row):
    return _labels(' · '.join(filter(None, (row.level if row.gold else '', row.category, _standing(row)))))


def _chart_cards(screen):
    title, command = SECTIONS[screen.page]
    panels = []
    for goals in practice_groups(screen):
        head = goals[0]
        lines = []
        for row in goals:
            lines.append(practice_meta(row))
            lines.append(('普通目标 · ' if rewarded(row) else '') + row.goal)
            lines += filter(None, (rewarded(row) and row.gold, row.measurement, rewarded(row) and row.reward))
        lines.extend(dict.fromkeys(row.reference_note for row in goals if row.reference_note))
        if head.group_size > len(goals):
            lines.append(f'另有 {head.group_size-len(goals)} 个更早的目标')
        done = sum(row.progress_label in (REACHED, GOLDEN) for row in goals)
        panels.append(Panel('', copy.chart_line(head.chart), '\n'.join(lines),
                            f'已达成 {done} 项' if done else '', bool(done)))
    if not panels:
        empty = copy.EMPTY_LISTS[screen.page if screen.page in copy.EMPTY_LISTS else 'practices']
        panels.append(Panel('', *empty) if not screen.practice_total else Panel('', '这一页没有练习'))
    controls = _pages(command, screen, screen.practice_total, PRACTICE_PAGE_SIZE)
    controls += [(name, 'makina '+cmd) for name, cmd in (('当前推荐','任务'),
                 ('本周练习记录','本周练习记录'), ('历史练习','历史练习')) if cmd != command]
    if not screen.practice_total:
        controls.insert(0, ('自主练习', 'makina 自主练习'))
        if screen.page == 'archived_practices':
            controls.insert(1, ('共同经历', 'makina 共同经历'))
    controls.append(('返回主页','makina'))
    return Card('持续练习 · '+title, f'第 {screen.page_index} 页 · 共 {screen.practice_total} 张谱面', tuple(panels)), controls


def render(screen):
    from .render import _week, _compose as original
    if screen.companion:
        from .companion import render as render_companion
        return render_companion(screen)
    budget = budget_line(screen)
    page, notice = screen.page, copy.notice_text(screen.notice)
    caption = ''
    scene, original_card = None, None
    text_only = False
    if page in SECTIONS:
        original_card, controls = _chart_cards(screen)
        scene = screen if screen.practices else None
        text = original_card.transcript()
    elif page == 'week_records':
        panels = tuple(Panel(row.date, copy.chart_line(row.chart) if row.chart else '练习记录', row.description)
                       for row in screen.history)
        # The empty note is a plain card, not a dated entry.
        original_card = Card('本周练习记录', '', panels or (Panel('', '本周尚无练习记录'),), timeline=bool(panels))
        text = original_card.transcript()
        controls = _pages('本周练习记录', screen, screen.history_total, 6) + list(NAV)
    elif page == 'week':
        scene = screen
        text = '真希奈 · 本周成长\n' + _week(screen.week) + '\n' + budget
        if note := corrected_allowance(screen.week):
            text += '\n' + note
        if screen.bonus:
            text += '\n' + bonus_text(screen.bonus)
        text += '\n\n' + copy.RULES + '\n' + '\n'.join(copy.week_rules(bool(screen.bonus)))
        controls = NAV
    elif page in ('preferences', 'focus', 'intensity'):
        scene = screen
        text = f'真希奈 · 练习偏好\n练习方向 · {screen.focus}　练习强度 · {screen.intensity}'
        text += '\n' + (copy.PREFERENCE_SAVED if screen.preference_saved else copy.PREFERENCE_PENDING)
        if page in ('preferences', 'focus'):
            text += '\n' + '\n'.join(f'{name} · {note}' for name, note in copy.FOCUS_NOTES.items())
        if page in ('preferences', 'intensity'):
            text += '\n' + '\n'.join(f'{copy.intensity(name)} · {note}' for name, note in copy.INTENSITY_NOTES.items())
        if page in ('focus', 'intensity'):
            text += '\n' + (copy.FOCUS_PROMPT if page == 'focus' else copy.INTENSITY_PROMPT)
        controls = controls_for(screen)
    elif page == 'settle':
        scene = screen
        text = '练习进度\n' + notice
        controls = NAV
    else:
        reply = original(replace(screen, continuous=False))
        text, controls, caption = reply.text, reply.controls, reply.caption
        scene = replace(reply.screen, continuous=True) if reply.screen is not None else None
        original_card = reply.card
        text_only = reply.card is None
        if page == 'home':
            text += '\n' + budget
            text += '\n' + copy.PREFERENCE_PENDING
            original_card = replace(original_card, panels=original_card.panels +
                                    (Panel('推荐偏好', '', copy.PREFERENCE_PENDING),))
            # Opening the home page can settle new plays; say so instead of dropping the result.
            if screen.notice.code == NoticeCode.SETTLED and screen.notice.completed:
                text += '\n' + notice
                caption = '\n'.join(filter(None, (caption, notice)))
    controls = tuple(dict.fromkeys(
        copy.CURRENT_BUTTON if command == copy.CURRENT_BUTTON[1] else (_labels(label), command)
        for label, command in controls if not label.startswith('查看本周委托')))
    text, caption = _labels(text), _labels(caption)
    if page in ('practices', 'commissions', 'week', 'settle', 'preferences', 'focus', 'intensity'):
        additions = tuple(dict.fromkeys(filter(None, (screen.collection.announcement, screen.legacy.announcement))))
        text += ''.join('\n'+item for item in additions)
        caption = '\n'.join(additions)
    title, _, body = text.partition('\n')
    # Rendering precisely this DTO copy keeps the image and text fallback consistent.
    card = None if text_only else Card(title, '', (Panel('', '', body),))
    if original_card is not None:
        panels = tuple(replace(p, label=_labels(p.label), title=_labels(p.title), body=_labels(p.body))
                       for p in original_card.panels)
        if page == 'home':
            panels += (Panel('本周奖励', budget),)
        card = replace(original_card, title=_labels(original_card.title), subtitle=_labels(original_card.subtitle), panels=panels)
    check_visible(text, controls)
    check_visible(caption)
    return RenderedReply(text, controls, card, caption, scene)
