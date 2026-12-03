"""Pure, guarded QQ rendering. Only explicit display DTOs are accepted."""
from collections import Counter
from itertools import groupby
from ..reason_codes import NoticeCode

from . import collection, copy, legacy
from .controls import HOME, PRACTICE_PAGE_SIZE, controls_for, listed_practices, practice_page
from .models import Card, Panel, RenderedReply, ScreenDisplay
from .safety import check_visible

# Pages with their own picture layout in presentation.layouts.
PICTURES = frozenset(('home', 'practices', 'detail'))


def _growth(p):
    progress = '已满级' if p.needed is None else f'本级经验 {p.progress}/{p.needed}'
    return f'等级 {p.level} · {progress}\n累计经验 {p.experience} · 星砂 {p.sand}'


def _bond(p):
    progress = '已满级' if p.bond_needed is None else f'本级羁绊 {p.bond_progress}/{p.bond_needed}'
    return f'羁绊等级 {p.bond_level} · {progress}\n累计羁绊 {p.bond}'


def _week(week):
    stage = '还没领取阶段奖励' if week.stage == 0 else '已到达「' + copy.stage_name(week.stage) + '」'
    return f'{week.start} 至 {week.end} · 本周成长 {week.growth}/100\n{stage}\n{week.phase}'


def _pages(index, total, size=6):
    pages = max(1, (total + size - 1) // size)
    return f'第 {index}/{pages} 页' if index <= pages else f'这一页还没有记录，共 {pages} 页。'


def _chart(chart):
    if not chart.name:
        return copy.MISSING_CHART
    parts = [chart.name]
    if chart.difficulty:
        parts.append(chart.difficulty)
    if chart.stars:
        parts.append(f'{chart.stars}★')
    return ' · '.join(parts)


def _practice(row, *, detail=False):
    lines = [f'练习 {row.number} · {row.level} · {row.category} · {row.status}', _chart(row.chart), row.goal]
    if detail:
        if row.recommended:
            lines.append(copy.RECOMMENDED + '。')
        lines.extend((row.condition, f'这项练习最多积累 {row.growth} 点成长值。'))
        feedback = copy.feedback(row.feedback)
        if feedback:
            lines.append(feedback)
    return '\n'.join(lines)


def _render(screen):
    p, week, page = screen.profile, screen.week, screen.page
    prefs = f'练习方向 · {screen.focus}　任务强度 · {screen.intensity}'
    if page in ('preferences', 'focus', 'intensity'):
        lines = ['真希奈 · 练习偏好', prefs, f'本周还可以替换 {screen.exchanges_left} 次练习。']
        if screen.preference_saved:
            lines.append('记下啦。我们会按这个选择安排还没约好的练习。')
        if page == 'focus':
            lines.append('想往哪个方向练习？选一个你感兴趣的方向吧。')
        elif page == 'intensity':
            lines.append('想轻松一些，还是试着往前走一步？')
        return '\n'.join(lines)
    if page == 'growth':
        return '真希奈 · 成长档案\n' + _growth(p) + '\n' + collection.collection_summary(screen.collection)
    if page == 'bond':
        return '真希奈 · 我们的羁绊\n' + _bond(p) + '\n一起练习的日子，会慢慢积累成我们的羁绊。'
    if page == 'week':
        counts = Counter(row.level for row in screen.practices
                         if row.status not in (copy.STATUS['replaced'], copy.STATUS['invalid'], copy.STATUS['abandoned']))
        lines = ['真希奈 · 本周计划', _week(week), prefs]
        if week.available_stages:
            lines.append('本周成长阶段：' + '、'.join(copy.STAGES[:week.available_stages]))
        else:
            lines.append(copy.WEEK_PENDING)
        lines.extend(label + (' · ' + str(counts[label]) + ' 项' if counts[label] else ' · 暂无适合的练习')
                     for label in copy.LEVELS.values())
        return '\n'.join(lines)
    if page == 'practice_buttons':
        return '选择图中对应的练习编号，查看目标和完成条件。'
    if page == 'practices':
        rows = practice_page(screen)
        blocks = [f'本周练习 · {len(rows)} 项']
        for label, group in groupby(rows, key=lambda row: row.level):
            blocks.append(label)
            for row in group:
                blocks.append(f'练习 {row.number} · {row.category} · {row.status}\n{_chart(row.chart)}\n{row.goal}')
        if not rows:
            blocks.append(copy.EMPTY_PRACTICES)
        return '\n\n'.join(blocks)
    if page == 'commissions':
        rows = listed_practices(screen)
        lines = [f'真希奈 · 本周委托 · {_pages(screen.page_index, len(rows), PRACTICE_PAGE_SIZE)}']
        lines.extend(_practice(row) for row in practice_page(screen))
        if not rows:
            lines.append(copy.EMPTY_PRACTICES)
        return '\n\n'.join(lines)
    if page in ('detail', 'accept', 'abandon', 'replace'):
        row = next((row for row in screen.practices if row.number == screen.selected_practice), None)
        if page == 'replace' and screen.notice.code == NoticeCode.EXCHANGED:
            lines = [f'新的练习 {row.number} · {row.level}' if row else copy.MISSING_PRACTICE]
        else:
            lines = [_practice(row, detail=page == 'detail') if row else copy.MISSING_PRACTICE]
        if page in ('detail', 'replace'):
            lines.append(f'本周剩余替换次数 · {screen.exchanges_left}')
        notice = copy.notice_text(screen.notice)
        if notice and notice != lines[0]:
            lines.append(notice)
        return '\n'.join(lines)
    if page == 'settle':
        completed = [row for row in screen.practices if row.status == copy.STATUS['completed']]
        encouragement = ''
        if screen.notice.completed and len({row.category for row in completed}) > 1:
            encouragement = '\n这周已经试过好几种练习了，一起把这些收获记下来吧。'
        elif screen.notice.completed and len(completed) >= 2:
            encouragement = '\n又一起完成了一项练习，慢慢累积也很棒。'
        elif screen.notice.completed:
            encouragement = '\n这周的第一项练习完成啦。'
        return '真希奈 · 练习进度\n' + copy.notice_text(screen.notice) + encouragement + '\n' + _week(week) + '\n' + _growth(p)
    if page == 'rewards':
        lines = ['真希奈 · 本周收获 · ' + _pages(screen.page_index, screen.rewards_total)]
        for reward in screen.rewards:
            gains = ' · '.join(f'{label} +{value}' for label, value in
                (('成长值', reward.growth), ('经验', reward.experience), ('星砂', reward.sand), ('羁绊', reward.bond)) if value)
            chart = '\n' + _chart(reward.chart) if reward.chart is not None else ''
            lines.append(f'{reward.date} {reward.label}' + chart + ('\n' + gains if gains else ''))
        if not screen.rewards_total:
            lines.append('这一周还没有新的收获，慢慢练习就好。')
        return '\n'.join(lines)
    if page == 'history':
        lines = ['真希奈 · 成长记录 · ' + _pages(screen.page_index, screen.history_total)]
        lines.extend(row.date + ' ' + row.description + ('\n' + _chart(row.chart) if row.chart is not None else '')
                     for row in screen.history)
        if not screen.history_total:
            lines.append('从接下来的练习开始，一起留下成长记录吧。')
        return '\n'.join(lines)
    return copy.HELP


def render(screen):
    if not isinstance(screen, ScreenDisplay):
        raise TypeError('Makina renderer requires a ScreenDisplay DTO')
    page = collection.PAGES.get(screen.page) or legacy.PAGES.get(screen.page)
    if screen.page == 'home':
        p, week = screen.profile, screen.week
        summary, title = collection.collection_summary(screen.collection).splitlines()
        panels = [Panel('我的收藏', title, summary),
                  Panel('成长档案', f'星砂 {p.sand}', _growth(p).splitlines()[0] +
                        f'　·　累计经验 {p.experience}\n' + _bond(p)),
                  Panel('本周练习', f'{week.start} 至 {week.end}', _week(week).partition(' · ')[2] +
                        f'\n练习方向 · {screen.focus}　任务强度 · {screen.intensity}', progress=(week.growth, 100)),
                  Panel('太鼓履历与共同成长', '已有收藏　·　一起走过的旅程',
                        '太鼓履历收录可确认的成绩与皇冠，纪念称号永久保留。\n共同成长继续记录练习、成就和回忆。')]
        reply = collection.picture('真希奈 · 一起练习吧', '', panels, controls_for(screen),
            copy.notice_text(screen.notice) if screen.notice.code == NoticeCode.INITIALIZED else '')
    elif screen.page == 'purchase_result':
        receipt = collection.product(screen)
        reply = RenderedReply(receipt.caption or receipt.text, receipt.controls)
    elif screen.page == 'wear_result':
        reply = RenderedReply('', (collection.TITLES, collection.BAG, collection.HOME))
    elif screen.page == 'detail' and any(row.number == screen.selected_practice for row in screen.practices):
        # The practice card is a picture; a pending notice stays as its short caption.
        text = _render(screen)
        notice = copy.notice_text(screen.notice)
        caption = notice if notice and text.endswith('\n' + notice) else ''
        body = text[:-len(caption) - 1] if caption else text
        title, *rest = body.splitlines()
        card = Card(title, '', (Panel('', rest[0] if rest else '', '\n'.join(rest[1:])),))
        reply = RenderedReply(body, controls_for(screen), card, caption)
    else:
        reply = page(screen) if page else RenderedReply(_render(screen), controls_for(screen))
    if screen.page == 'practices':
        from .image import practice_card
        reply = RenderedReply(reply.text, reply.controls, practice_card(reply.text))
    caption = '\n'.join(dict.fromkeys(filter(None, (screen.collection.feedback, reply.caption,
                                                   screen.collection.announcement, screen.legacy.announcement))))
    parts = (reply.text, caption)
    scene = screen if reply.card is not None and screen.page in PICTURES else None
    reply = RenderedReply('\n'.join(dict.fromkeys(p for p in parts if p)), reply.controls, reply.card, caption, scene)
    check_visible(reply.text, reply.controls)
    return reply


def help_reply():
    check_visible(copy.HELP, HOME)
    return RenderedReply(copy.HELP, HOME)
