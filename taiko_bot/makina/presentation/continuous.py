"""Continuous goals and independent weekly allowance using the shared card layout."""
from dataclasses import replace

from . import copy
from .controls import PRACTICE_PAGE_SIZE, listed_practices, controls_for
from .models import Card, Panel, RenderedReply
from .safety import check_visible

NOTE = copy.CONTINUOUS_NOTE
NAV = (('查看持续练习', 'makina 任务'), ('本周额度', 'makina 周计划'), ('返回主页', 'makina'))


def _labels(text):
    for old, new in (('本周练习', '持续练习'), ('本周计划', '本周额度'), ('本周委托', '持续练习'),
                     ('任务强度', '练习强度')):
        text = text.replace(old, new)
    return text


def render(screen):
    from .render import _practice, _week, render as original
    budget = (f'本周奖励机会 {screen.opportunities_used}/{screen.opportunities_limit} · '
              f'剩余 {max(0, screen.opportunities_limit-screen.opportunities_used)} 次')
    page, notice = screen.page, copy.notice_text(screen.notice)
    caption = ''
    scene, original_card = None, None
    if page in ('practices', 'practice_buttons', 'commissions'):
        rows = listed_practices(replace(screen, page='practices'))
        start = (screen.page_index-1)*PRACTICE_PAGE_SIZE
        shown = rows[start:start+PRACTICE_PAGE_SIZE]
        text = f'持续练习 · 第 {screen.page_index} 页 · 共 {len(rows)} 项\n' + budget
        text += '\n\n' + '\n\n'.join(_practice(row) for row in shown)
        if not shown:
            text += '\n' + copy.EMPTY_PRACTICES
        controls = [(f'查看练习详情 {r.number}', f'makina 详情 {r.number}') for r in shown]
        if screen.page_index > 1:
            controls.append(('上一页', f'makina 任务 {screen.page_index-1}'))
        if start+PRACTICE_PAGE_SIZE < len(rows):
            controls.append(('下一页', f'makina 任务 {screen.page_index+1}'))
        controls += NAV[1:]
        text += '\n\n' + NOTE
    elif page == 'week':
        text = '真希奈 · 本周额度\n' + _week(screen.week) + '\n' + budget + '\n' + NOTE
        text += '\n周一零时恢复新周额度，未用次数不结转；延迟更新按实际游玩周结算。'
        controls = NAV
    elif page in ('detail', 'accept', 'abandon', 'replace'):
        row = next((r for r in screen.practices if r.number == screen.selected_practice), None)
        text = _practice(row) + '\n' + row.condition if row else '没有找到这项持续练习。'
        text += '\n同谱多种成长行为共享一个奖励机会，目标不在周一到期。\n' + budget
        if row:
            text += '\n' + copy.detail_line(row)
        if notice:
            text += '\n' + notice
        controls = [c for c in controls_for(screen) if not c[0].startswith('替换练习')]
    elif page in ('preferences', 'focus', 'intensity'):
        text = f'真希奈 · 练习偏好\n练习方向 · {screen.focus}　练习强度 · {screen.intensity}'
        text += '\n偏好调整不结束已有目标，也不重置周奖励额度。'
        if screen.preference_saved:
            text += '\n' + copy.PREFERENCE_SAVED
        if page in ('focus', 'intensity'):
            text += '\n' + (copy.FOCUS_PROMPT if page == 'focus' else copy.INTENSITY_PROMPT)
        controls = controls_for(screen)
    else:
        reply = original(replace(screen, continuous=False))
        text, controls, caption = reply.text, reply.controls, reply.caption
        # The old settlement scene does not draw the independent allowance.
        scene = replace(reply.screen, continuous=True) if reply.screen is not None and page != 'settle' else None
        original_card = reply.card
        if page in ('home', 'settle'):
            text += '\n' + budget + '\n' + NOTE
    controls = tuple(dict.fromkeys((_labels(label), command) for label, command in controls
                                  if not label.startswith('查看本周委托')))
    text, caption = _labels(text), _labels(caption)
    if page in ('practices', 'practice_buttons', 'commissions', 'week', 'detail', 'accept', 'abandon', 'replace',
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
        if page in ('home', 'settle'):
            panels += (Panel('本周额度', budget, NOTE),)
        card = replace(original_card, title=_labels(original_card.title), subtitle=_labels(original_card.subtitle), panels=panels)
    check_visible(text, controls)
    check_visible(caption)
    return RenderedReply(text, controls, card, caption, scene)
