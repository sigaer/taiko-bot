"""The full directory of Makina commands, one line each."""
from . import parts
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
# Home already links the everyday pages. These are the ones it has no room for.
BUTTONS = (('自主练习', 'makina 自主练习'), ('适用目标', 'makina 适用目标'), ('成长对照', 'makina 成长对照'), ('季度篇章', 'makina 季度'),
           ('周年', 'makina 周年'), ('月报', 'makina 月报'), ('故事', 'makina 故事'), ('衣橱', 'makina 衣橱'), ('成就', 'makina 成就'), ('返回主页', 'makina'))
LEAD = '发「makina 清单」就能打开清单，其他入口也一样。'


def render(screen):
    panels = tuple(Panel('', title, '\n'.join(f'makina {name} · {text}' for name, text in rows))
                   for title, rows in screen.feature)
    card = Card('更多', LEAD, panels)
    return RenderedReply(card.transcript(), BUTTONS, card, '', screen)


def draw(c, screen):
    y = parts.header(c, '更多', '从下方选择分类或直接打开常用页面。' if c.clickable else LEAD) + 8
    left = MARGIN + 36
    for title, rows in screen.feature:
        mark, top = len(c.ops), y + 20
        y = top + 26
        y += c.text(left, y, title, 32, TEAL, 'bold', line=48) + 8
        for index, (name, text) in enumerate(rows):
            if index:
                c.rect(left, y, INNER - 72, 2, RULE)
            c.text(left, y, name, 31, INK, 'bold', line=68)
            c.text(left + 200, y, text, 28, BODY, line=68)
            y += 68
        y += 16
        parts.card(c, mark, top, y, 30)
    return y + MARGIN
