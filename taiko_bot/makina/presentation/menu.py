"""The full directory of Makina commands, one line each."""
from . import parts
from .canvas import BODY, INK, INNER, MARGIN, RULE, TEAL, WIDTH
from .models import Card, Panel, RenderedReply

GROUPS = (
    ('下一次练什么', (('清单', '排好下次想练的歌'), ('适用目标', '挑一张正合适的谱面'),
                 ('任务', '看所有还在继续的目标'), ('偏好', '调整练习方向和强度'))),
    ('练完看变化', (('结算', '看这次的突破和收获'), ('周计划', '看本周成长和加成'),
                ('奖励', '看每一笔入账'), ('成长对照', '和最初的自己比一比'))),
    ('翻翻以前', (('回信', '读真希奈写的周信'), ('月报', '回顾一个月的练习'), ('个人回忆', '看一起留下的瞬间'),
               ('回忆', '翻开纪念册'), ('季度', '看这十二周的篇章'), ('周年', '读周年来信'), ('履历', '看认识之前的成绩'))),
    ('我们之间', (('聊聊', '热身、回忆或休息'), ('羁绊', '看我们熟悉到哪一步'), ('故事', '读已经解锁的故事'),
               ('称呼', '告诉她怎么叫你'))),
    ('收藏与装扮', (('商店', '用星砂挑喜欢的'), ('衣橱', '搭配已经拥有的'), ('主题', '看本季主题'),
                ('成长礼物', '看等级和羁绊的礼物'), ('成就', '看达成过的事'))),
)
BUTTONS = (('下次清单', 'makina 清单'), ('适用目标', 'makina 适用目标'), ('周信', 'makina 回信'),
           ('个人回忆', 'makina 个人回忆'), ('羁绊', 'makina 羁绊'), ('衣橱', 'makina 衣橱'),
           ('商店', 'makina 商店'), ('成就', 'makina 成就'), ('太鼓履历', 'makina 履历'), ('返回主页', 'makina'))
LEAD = '每行开头的词，前面加上「makina」发给我就能打开。'


def render(screen):
    panels = tuple(Panel('', title, '\n'.join(f'makina {name} · {text}' for name, text in rows))
                   for title, rows in screen.feature)
    card = Card('更多', LEAD, panels)
    return RenderedReply(card.transcript(), BUTTONS, card, '', screen)


def draw(c, screen):
    y = parts.header(c, '更多', LEAD) + 8
    left, right = MARGIN + 36, WIDTH - MARGIN - 36
    for title, rows in screen.feature:
        mark, top = len(c.ops), y + 20
        y = top + 26
        y += c.text(left, y, title, 32, TEAL, 'bold', line=48) + 8
        for index, (name, text) in enumerate(rows):
            if index:
                c.rect(left, y, INNER - 72, 2, RULE)
            c.text(left, y, name, 31, INK, 'bold', line=68)
            c.text(right, y, text, 28, BODY, anchor='r', line=68)
            y += 68
        y += 16
        parts.card(c, mark, top, y, 30)
    return y + MARGIN
