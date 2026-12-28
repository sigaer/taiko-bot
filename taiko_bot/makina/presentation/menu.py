"""The full directory of Makina commands, one line each."""
from dataclasses import dataclass

from . import copy, parts
from .canvas import BODY, INK, INNER, MARGIN, RULE, TEAL
from .models import Card, Panel, RenderedReply

GROUPS = (
    ('下一次练什么', (('自主练习', '从自己练过的歌里挑一首'), ('清单', '排好下次想练的歌'), ('适用目标', '从已有的推荐目标里选'),
                 ('任务', '看当前推荐和达成条件'), ('历史练习', '找换下来的推荐目标'), ('偏好', '调整练习方向和强度'))),
    ('练完看变化', (('结算', '看这次记下的练习和收获'), ('周计划', '看本周成长和加成'),
                ('奖励', '看本周每一笔入账'), ('共同经历', '回看最近练过的歌'), ('成长对照', '看同一张谱的前后变化'))),
    ('翻翻以前', (('回信', '读我每周写给你的信'), ('月报', '回顾一个月的练习'), ('个人回忆', '看一起留下的瞬间'),
               ('回忆', '翻开纪念册'), ('季度', '看这十二周的篇章'), ('周年', '读周年来信'), ('履历', '看太鼓成绩与皇冠收藏'))),
    ('我们之间', (('聊聊', '热身、回忆或休息'), ('羁绊', '看我们熟悉到哪一步'), ('故事', '读已经解锁的故事'),
               ('称呼', '告诉我怎么叫你'), ('习惯提示', '要不要我提起你的习惯'))),
    ('收藏与装扮', (('成长', '看经验、成就和称号统计'), ('商店', '用星砂挑喜欢的'), ('衣橱', '搭配已经拥有的'), ('主题', '看本季主题'),
                ('成长礼物', '看等级和羁绊的礼物'), ('成就', '看达成过的事'))),
)
MENUS = {
    '练习菜单': ('自主练习', '清单', '适用目标', '任务', '历史练习', '偏好', '结算', '奖励'),
    '成长菜单': ('成长', '成长礼物', '周计划', '共同经历', '成长对照', '履历', '成就', '历史'),
    '收藏菜单': ('商店', '衣橱', '主题', '档案商店', '收藏目标', '称号', '背包', '回忆'),
    '往来菜单': ('回信', '月报', '季度', '周年', '故事', '称呼', '习惯提示', '聊聊', '羁绊'),
}
LABELS = {'结算': '只结算已有成绩', '偏好': '练习偏好', '清单': '练习清单', '回忆': '固定纪念册'}
HOME = ('返回主页', 'makina 主页')
MORE = ('更多玩法', 'makina 更多')
DESCRIPTION = {name: text for _, rows in GROUPS for name, text in rows}
DESCRIPTION.update(历史='查看成长记录', 档案商店='往季主题仍可兑换', 收藏目标='看看还差多少星砂', 称号='试戴或换上称号',
                   背包='查看已收下的称号', 主题='本季及往季主题')
BUTTONS = tuple((name, 'makina ' + name) for name in MENUS) + (
    ('只结算已有成绩', 'makina 结算'), ('练习偏好', 'makina 偏好'), ('成就', 'makina 成就'),
    ('回忆相册', 'makina 回忆相册'), ('帮助', 'makina 帮助'), HOME)
LEAD = '从分类里找玩法，也可以只结算已有成绩。'


@dataclass(frozen=True, slots=True)
class Directory:
    title: str
    lead: str
    groups: tuple
    controls: tuple


def directory(data, catalog):
    page = data['page']
    if not page:
        return Directory('更多玩法', LEAD, GROUPS, BUTTONS)
    if page in MENUS:
        names = MENUS[page]
        controls = tuple((LABELS.get(name, name), 'makina ' + name) for name in names)
        rows = tuple((name, DESCRIPTION[name]) for name in names)
        return Directory(page, '选择想打开的页面。', (('常用入口', rows),),
                         controls + ((MORE,) if len(controls) == 9 else (MORE, HOME)))
    if page == '挑首歌':
        links = [('最近练过', 'makina 自主练习'), ('推荐目标', 'makina 适用目标'),
                 ('推荐歌曲', '推荐歌曲'), ('练习偏好', 'makina 偏好')]
        lead = '自己选歌也能成长。想试试新目标，可以看推荐歌曲。'
        rows = [('最近练过', '回看最近的自主练习'), ('推荐目标', '从已经送达的目标里挑选'),
                ('推荐歌曲', '查看或生成一批推荐'), ('练习偏好', '调整方向和强度')]
        for i, item in enumerate(data['recent'], 1):
            label = f'第 {i} 首'
            rows.append((label, copy.chart_line(catalog[item['chart']]) + (' · 已在清单里' if item['listed'] else '')))
            if not item['listed']:
                links.append(('加入' + label, f"makina 加入清单 自主 {item['play']}"))
        links.append(('练习清单', 'makina 清单'))
    elif page == '羁绊故事':
        lead = '一起练过的日子，慢慢写成了故事。'
        links = [('羁绊进度', 'makina 羁绊'), ('已解锁故事', 'makina 故事'), ('成长礼物', 'makina 成长礼物')]
        rows = [('羁绊进度', DESCRIPTION['羁绊']), ('已解锁故事', '按篇章翻阅，未读优先'),
                ('成长礼物', DESCRIPTION['成长礼物'])]
        for hint in data['stories']:
            rows.append(('新故事', hint.text))
            links.append(('翻开故事', hint.command))
    else:
        lead = '翻一翻练习留下的回忆，也可以读信和月报。'
        names = ('个人回忆', '回忆', '回信', '月报', '季度', '周年')
        links = [(LABELS.get(name, name), 'makina ' + name) for name in names]
        rows = [(label, DESCRIPTION[name]) for (label, _), name in zip(links, names)]
        if 'memory' in data:
            rows.append(('回忆卡', data['memory'][0]))
            links.append(data['memory'])
        for hint in data['chapters']:
            rows.append((hint.label, hint.text))
            links.append((hint.label, hint.command))
    return Directory(page, lead, (('从这里开始', tuple(rows)),), (*links, HOME))


def render(screen):
    menu = screen.feature
    prefix = 'makina ' if menu.title == '更多玩法' or menu.title in MENUS else ''
    panels = tuple(Panel('', title, '\n'.join(f'{prefix}{name} · {text}' for name, text in rows))
                   for title, rows in menu.groups)
    card = Card(menu.title, menu.lead, panels)
    return RenderedReply(card.transcript(), menu.controls, card, '', screen)


def draw(c, screen):
    menu = screen.feature
    y = parts.header(c, menu.title, menu.lead) + 8
    left = MARGIN + 36
    for title, rows in menu.groups:
        mark, top = len(c.ops), y + 20
        y = top + 26
        y += c.text(left, y, title, 32, TEAL, 'bold', line=48) + 8
        for index, (name, text) in enumerate(rows):
            if index:
                c.rect(left, y, INNER - 72, 2, RULE)
            c.text(left, y, name, 31, INK, 'bold', line=68)
            y += 12 + c.paragraph(left + 208, y + 12, text, 28, BODY, width=INNER - 280, line=44) + 12
        y += 16
        parts.card(c, mark, top, y, 30)
    return y + MARGIN
