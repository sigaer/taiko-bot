"""Shared wording and actions for the home, conversation, progress and review pictures."""
from collections import Counter
from dataclasses import replace

from . import collection, copy
from .models import Card, Panel, RenderedReply
from .safety import check_visible

CHAT = ('和我聊聊', 'makina 聊聊')
MOMENTS = ('共同经历', 'makina 共同经历')
WEEK = ('本周成长', 'makina 周计划')
CHOICES = ('适用目标', 'makina 适用目标')
OWN = ('自主练习', 'makina 自主练习')
SETTLE = ('查看练习进度', 'makina 结算')
CHAT_CHOICES = (('选首热身', 'makina 聊聊 热身'), ('聊聊回忆', 'makina 聊聊 回忆'),
                ('歇一会儿', 'makina 聊聊 休息'))
PICK = ('挑首歌', 'makina 挑首歌')
LIST = ('练习清单', 'makina 清单')
ALBUM = ('回忆相册', 'makina 回忆相册')
LETTER = ('新回信', 'makina 新回信')
SYNC = ('更新并结算', 'makina 更新并结算')
HELP = ('查看帮助', 'makina 帮助')
MORE = '更多玩法里可以查看成就、履历和全部分类。'


def home_links(info):
    return (CHAT, WEEK, PICK, LIST, ('星砂商店', 'makina 商店'), ('我的衣橱', 'makina 衣橱'),
            ('羁绊故事', 'makina 羁绊故事'), LETTER if info.unread else ALBUM,
            SYNC if info.update else HELP, ('更多玩法', 'makina 更多'))


def home_step(info, goals, update):
    if not update:
        return HELP, '当前来源无法核实新练习。请切到已绑定的广场或 Hiroba 账号。'
    if not info['has_scores']:
        return SYNC, '先记下成绩起点。以后可以自主练习，也可以从「挑首歌」查看推荐歌曲。'
    if info.get('pending_history') and not goals:
        return WEEK, '等练习记录补全，再看本周的变化。'
    if info.get('quick_play') in ('listed', 'full'):
        return LIST, '从练习清单查看进度，也可以调整下次练习的顺序。'
    if goals:
        return PICK, '挑首歌 → 推荐目标。练喜欢的歌也能成长，推荐目标另有奖励。'
    if info.get('quick_play'):
        return PICK, '挑首歌 → 最近练过。加入清单只记下练习计划，不会新增推荐目标。'
    if info.get('practised'):
        return PICK, '暂时没有适用目标。挑首歌 → 最近练过。自主练习时，练喜欢的歌也能成长。'
    return PICK, '暂时没有适用目标。自主练习时，练喜欢的歌也能成长。也可以从「挑首歌」查看推荐歌曲。'


def _join(*parts):
    return '\n'.join(filter(None, parts))


def notice(screen):
    if screen.companion.pending_history:
        return '部分练习记录待核实，等记录补全再确认日期和变化。'
    if screen.page == 'settle' and screen.companion.moment and not screen.notice.completed:
        return '这次练习已经记下了。'
    return copy.notice_text(screen.notice)


def extra_hint(extra):
    suffix = extra.hint
    if extra.done:
        suffix += f' +{extra.amount}'
    elif '还差' in extra.hint:
        suffix += f' · 达成 +{extra.amount}'
    return suffix


def bonus_line(extra):
    return f'{extra.name} {extra.progress} · {extra_hint(extra)}'


def featured_extras(screen):
    if not screen.bonus:
        return ()
    names = ('开场鼓点', '连周同行') if screen.companion.self_only else ('三档齐鸣', '金色三重奏')
    return tuple(e for e in screen.bonus.extras if e.name in names)


def progress(screen):
    return tuple(bonus_line(e) for e in featured_extras(screen))


def full_notice(screen):
    from .continuous import corrected_allowance
    if note := corrected_allowance(screen.week):
        return note
    if 0 < screen.opportunities_limit <= screen.opportunities_used:
        return f'本周 {screen.opportunities_limit} 张基础名额已满，进步和回忆照常记录。'
    return ''


def allowance(screen):
    from .continuous import budget_line, corrected_allowance
    lines = [budget_line(screen)]
    if note := corrected_allowance(screen.week):
        lines.append(note)
        return tuple(lines)
    full = 0 < screen.opportunities_limit <= screen.opportunities_used
    if screen.companion and screen.companion.self_only:
        lines.append(full_notice(screen) or '每周每张谱只占一次基础名额。')
        return tuple(lines)
    if screen.bonus:
        remaining = screen.bonus.cap - screen.bonus.earned
        targets = f'目标奖励还可得 {remaining}（上限）' if remaining else '目标奖励已满'
        extras = '周加成已拿齐' if all(e.done for e in screen.bonus.extras) else '周加成另计'
        if full:
            lines.append(f'基础奖励已满 · {targets} · {extras}')
        else:
            lines.append(f'目标奖励 {screen.bonus.earned}/{screen.bonus.cap} · {targets}' if not remaining
                         else f'目标奖励 {screen.bonus.earned}/{screen.bonus.cap} · {extras}')
    elif full:
        lines.append('基础奖励已满，新的练习和回忆照常记。')
    return tuple(lines)


def goal_text(goal, same):
    label = '接着练这张谱' if same else copy.chart_line(goal.chart)
    return _join(f'推荐目标 · {goal.level} · {label}', goal.reading, goal.ordinary, goal.gold, goal.focus, goal.benefit)


def moment_text(moment):
    return _join(moment.date + ' · ' + copy.chart_line(moment.chart), moment.result)


def action_text(info):
    if not info.primary:
        return ''
    label, command = info.primary
    from ..interaction import portable
    return f'下一步 · {label}「{command}」' if portable(command) else f'下一步 · {label}'


PAGE_SIZE = 3


def page_rows(section, index, rows):
    return collection.paginate(rows, index, PAGE_SIZE, section)


def turn_page(links):
    return '　'.join(f'{label}「{command}」' for label, command in links)


def suggestions(screen):
    info = screen.companion
    rows, page, links = page_rows(info.title, screen.page_index, info.options)
    heading = ('从已送达的目标中选出 · ' + page) if rows else '还没有适用的目标'
    common = ''
    if len(rows) > 1 and rows[0].benefit and all(item.benefit == rows[0].benefit for item in rows):
        common = '本页奖励条件 · ' + rows[0].benefit
        rows = tuple(replace(row, benefit='') for row in rows)
    return rows, heading, common, links


def _timeline(items, expanded):
    """Group *after* paging. Old page links and receipts still refer to the original moments."""
    runs = []
    for item in items:
        if not runs or expanded or not item.continues:
            runs.append([])
        runs[-1].append(item)
    for run in runs:
        first = run[0]
        title = copy.chart_line(first.chart)
        if len(run) == 1:
            yield Panel(first.date, title,
                        _join(first.result.replace(' · 个人最佳', '\n个人最佳'), first.detail, first.labels))
            continue
        weeks = max(item.recorded_weeks for item in run)
        dates = Counter(item.summary_date for item in run)
        label = '自主练习' if first.self_chosen else '同谱练习'
        notes = dict.fromkeys(note for item in run for note in item.labels.split(' · ') if note)
        # A receipt may cover more than one play. Count records, never attempts.
        yield Panel(f'{label} · 本页 {len(run)} 条记录', title,
                    _join(f'这张谱至少 {weeks} 周有记录' if weeks > 1 else '',
                          *(f'{date} · {count} 条' for date, count in dates.items()),
                          ' · '.join(notes)))


def _list(screen):
    info = screen.companion
    controls, panels = [], []
    if screen.page == 'experiences':
        expanded = info.topic == '明细'
        section = '共同经历 明细' if expanded else info.title
        items, page, links = page_rows(section, screen.page_index, info.records)
        panels.extend(_timeline(items, expanded))
        toggle = None
        if items and (expanded or len(panels) < len(items)):
            index = min(screen.page_index, (len(info.records) + PAGE_SIZE - 1) // PAGE_SIZE)
            toggle = (('返回概览', f'makina 共同经历 {index}') if expanded else
                      ('查看明细', f'makina 共同经历 明细 {index}'))
        if not items:
            start = ('挑一首想练的歌，练完可以回主页「更新并结算」。'
                     if info.update else '使用已绑定的广场或 Hiroba 账号，可核实练习经历。')
            if info.update and (screen.profile.experience or screen.opportunities_used):
                start = _join(copy.BINDING_SCOPE, start)
            panels.append(Panel('', '还没有可回看的共同经历', start))
        controls = [toggle, *links, info.primary, collection.MEMORIES, CHAT, CHOICES, OWN, collection.HOME]
        heading = '练习明细' if expanded else '最近的练习'
        subtitle = _join(f'{heading} · {page}', turn_page([toggle]) if toggle else info.instruction,
                         turn_page(links)) if items else ''
    else:
        items, heading, common, links = suggestions(screen)
        if screen.bonus:
            panels.append(Panel('本周加成 · 经验和星砂同额', '', _join(*progress(screen), common)))
        adds = []
        for index, goal in enumerate(items, 1):
            panels.append(Panel(f'第 {index} 首 · {goal.level}目标', copy.chart_line(goal.chart),
                                _join(goal.reading, goal.ordinary, goal.gold, goal.focus, goal.benefit)))
            if goal.number:
                adds.append((f'加入第 {index} 首', f'makina 加入清单 目标 {goal.number}'))
        if not items:
            panels.append(Panel('', '', _join(action_text(info), info.instruction)))
        else:
            panels.append(Panel('', '', info.instruction))
        controls = [info.primary, SETTLE if items else None, *adds, *links, copy.CURRENT_BUTTON, OWN, collection.HOME]
        subtitle = _join(heading, turn_page(links))
    return Card(info.title, subtitle, tuple(panels), timeline=screen.page == 'experiences' and bool(items)), controls


def _navigation(screen):
    info = screen.companion
    if screen.page == 'chat':
        here = f'makina 聊聊 {info.topic}'
        return (info.primary, *(link for link in CHAT_CHOICES if link[1] != here), MOMENTS, collection.MEMORIES, CHOICES, collection.HOME)
    if screen.page == 'settle':
        return (info.primary, MOMENTS, ('本周收获', 'makina 奖励'), WEEK, copy.CURRENT_BUTTON, OWN, CHAT, collection.HOME)
    return home_links(info)


def started(screen):
    """Before the first recorded practice, counters at zero only hide what to do next."""
    return bool(screen.week.growth or screen.opportunities_used or screen.profile.experience)


def _front(screen):
    info = screen.companion
    home = screen.page == 'home'
    title = '真希奈 · 一起练习' if home else info.title
    lines = [info.fact, moment_text(info.moment) if info.moment else '', info.reaction,
             '本次收获' if info.credits or screen.collection.announcement or screen.legacy.announcement else '',
             notice(screen), info.credits, screen.collection.announcement, screen.legacy.announcement]
    if screen.page == 'settle':
        lines.append(full_notice(screen))
    if info.options:
        lines.append(goal_text(info.options[0], info.continue_chart))
    lines.extend((action_text(info) if info.topic != '热身' or not info.options else '', info.instruction))
    if home:
        lines.extend(text for text, _, _ in screen.hints)
    if screen.page == 'chat':
        if info.topic == '休息':
            lines.append('想回来时，发「makina」就好。')
    else:
        if screen.bonus and (not home or started(screen)):
            lines += [*progress(screen), '周加成 · 经验和星砂同额']
            if info.self_only:
                lines.append('推荐目标奖励另计，详见「makina 周计划」。')
        if home:
            p = screen.profile
            if started(screen):
                lines.extend((*allowance(screen), f'本周成长 {screen.week.growth}/100'))
            lines.extend((
                          f'成长等级 {p.level} · 羁绊等级 {p.bond_level} · 累计经验 {p.experience} · 星砂 {p.sand}',
                          collection.collection_summary(screen.collection),
                          f'练习方向 · {screen.focus}　练习强度 · {screen.intensity}', MORE))
    return Card(title, '', (Panel('', '', _join(*lines)),)), _navigation(screen)


def render(screen):
    card, links = (_list(screen) if screen.page in ('experiences', 'suggestions') else _front(screen))
    controls = tuple(dict((link[1], link) for link in links if link).values())
    caption = ''
    if screen.page in ('suggestions', 'experiences'):
        caption = _join(copy.notice_text(screen.notice), screen.companion.credits)
    text = _join(card.transcript(), caption)
    check_visible(text, controls)
    check_visible(caption)
    return RenderedReply(text, controls, card, caption, screen)
