"""Legacy cards share the existing image and keyboard transport."""
from .collection import ACHIEVEMENTS, BAG, HOME, LEGACY, MEMORIES, paginate, picture
from .models import Panel

DETAIL = ('履历起点与当前', 'makina 履历详情')
MILESTONES = ('履历里程碑', 'makina 履历成就')
JOURNEY = ('共同成长', 'makina 共同成长')
DATES_NOTE = '日期表示观察时间，不是成绩取得时间。'
KEPT_NOTE = '已达成里程碑和称号始终保留。'
MILESTONE_NOTE = '只记录收藏，不增加经验或星砂'
EMPTY_MILESTONES = '等待可核实的成绩记录'
JOURNEY_SUBTITLE = '每一次练习，都从真实经历开始'
GROWTH_NOTE = '来自一起完成的有效练习，太鼓履历不增加成长值。'
JOURNEY_LINE = '已经记录的共同成长，会继续陪着你。'


def _journey(screen):
    count = sum(s.unlocked for f in screen.collection.families for s in f.stages)
    return Panel('与真希奈的共同成长', f'成长等级 {screen.profile.level}　·　羁绊等级 {screen.profile.bond_level}',
                 f'共同成长成就 {count} 项　·　成长回忆 {len(screen.collection.memories)} 段')


def unread(data):
    return '还没有读到你的成绩。', '更新后，这里会列出你的谱面和皇冠。'


def _unread(screen, title):
    return picture(title, '', [Panel('', *unread(screen.legacy)), _journey(screen)],
                   [('更新成绩', screen.legacy.update), JOURNEY, MEMORIES, HOME])


def overview(screen):
    data = screen.legacy
    if data.update:
        return _unread(screen, '我的太鼓履历')
    panels = [Panel('履历起点', data.origin, f'履历建立于 {data.established}')]
    for row in data.metrics[:2]:
        panels.append(Panel(row.name, row.value, row.note))
    crowns = '\n'.join(f'{row.name}　{row.value}' + ('\n' + row.note if row.note else '')
                       for row in data.metrics[2:])
    panels.append(Panel('皇冠收藏', '通关 · 全连 · 全良', crowns))
    count = sum(m.unlocked for m in data.milestones)
    families = tuple(dict.fromkeys(m.family for m in data.milestones))
    summary = '\n'.join(f'{family}　{sum(m.unlocked for m in data.milestones if m.family == family)} 阶段已达成'
                        for family in families)
    panels.append(Panel('永久履历里程碑', f'已达成 {count} 项', summary))
    panels.append(_journey(screen))
    return picture('我的太鼓履历', f'{data.source}\n当前成绩观察于 {data.observed}', panels,
                   [DETAIL, MILESTONES, JOURNEY, BAG, MEMORIES, HOME])


def detail(screen):
    data = screen.legacy
    if data.update:
        return _unread(screen, '履历起点与当前')
    panels = [Panel('履历起点', data.origin, f'履历建立于 {data.established}\n' + DATES_NOTE)]
    for before, latest in zip(data.baseline_metrics, data.metrics):
        panels.append(Panel(latest.name, f'当前 · {latest.value}',
                            f'起点 · {before.value}' + ('\n' + latest.note if latest.note else '')))
    panels.append(Panel('记录范围', data.source, data.comparison + '\n' + KEPT_NOTE))
    return picture('履历起点与当前', f'当前成绩观察于 {data.observed}', panels, [LEGACY, MILESTONES, JOURNEY, HOME])


def milestones(screen):
    rows, label, nav = paginate(screen.legacy.milestones, screen.page_index, 5, '履历成就')
    panels = [Panel(f'{row.family} · {row.goal}', row.name,
                    ('纪念称号 · ' + row.title + '\n' if row.title else '') + row.status,
                    '已达成' if row.unlocked else '未达成', row.unlocked) for row in rows]
    if not panels:
        panels.append(Panel('履历里程碑', EMPTY_MILESTONES))
    return picture('太鼓履历里程碑', f'{label}　·　{MILESTONE_NOTE}', panels,
                   nav + [LEGACY, BAG, JOURNEY, HOME])


def journey(screen):
    p = screen.profile
    panels = [_journey(screen),
              Panel('共同成长', f'累计经验 {p.experience}　·　累计羁绊 {p.bond}',
                    f'本周成长 {screen.week.growth}/100\n' + GROWTH_NOTE),
              Panel('一路留下的记录', '成就 · 回忆 · 本周练习', JOURNEY_LINE)]
    return picture('与真希奈的共同成长', JOURNEY_SUBTITLE, panels,
                   [('本周练习', 'makina 任务'), ACHIEVEMENTS, MEMORIES,
                    ('查看羁绊', 'makina 羁绊'), ('成长档案', 'makina 成长'), LEGACY, HOME])


PAGES = {'legacy': overview, 'legacy_detail': detail, 'legacy_milestones': milestones, 'journey': journey}
