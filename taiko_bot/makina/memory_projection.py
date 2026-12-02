"""Stable album page numbers and public copy, independent of achievement stages."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collection_catalog import BY_ID
from .presentation.models import MemoryDisplay


ENTRIES = {
    'practice': (1, '一起敲下的第一拍', '我们约好的第一项练习有了完成记录。', '还记得出发时的那一拍吗？我们的故事从这里开始。'),
    'score': (2, '比昨天再多一点', '第一次在练习里刷新了自己的成绩。', '那一点点进步，我也替你记下了。'),
    'specialist': (3, '为一项本领留的时间', '第一次为专项练习留出时间，并完成了它。', '愿意停下来细练，本身就很了不起。'),
    'fc': (4, '一路连到最后', '第一次在皇冠练习中留下全连记录。', '从第一拍到最后一拍，你把它们接在了一起。'),
    'df': (5, '每一拍都刚刚好', '第一次在皇冠练习中留下全良记录。', '最后一个音符落下的时候，一定很开心吧。'),
    'week': (9, '这一周的四种节奏', '这一周，我们完成了至少四个方向的练习。', '翻翻这一周，原来我们试了这么多不同的东西。'),
    'achievement': (10, '练习送来的纪念', '第一件成就称号收进了背包。', '以后看见它，就想想一路练过的鼓点吧。'),
    'purchase': (11, '用星砂挑的礼物', '第一次用练习攒下的星砂兑换了称号。', '这是你自己攒下、又亲手选中的礼物。'),
    'equip': (12, '戴上称号的那天', '纪念我们第一次记下你佩戴称号。', '看见主页上的称号，就知道这是你的故事。'),
}
for number, amount in enumerate((10, 30, 100), 6):
    ENTRIES[f'explore{amount}'] = (number, f'走过第 {amount} 张新谱', f'一起探索的不同新谱面达到 {amount} 张。',
                                   '曾经陌生的谱面，如今也有了你的足迹。')


def project_memories(rows, catalog):
    result = []
    for key, stamp, chart, item in rows:
        if key not in ENTRIES:
            continue
        number, name, description, companion = ENTRIES[key]
        date = (datetime.fromtimestamp(stamp, ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M')
                if stamp is not None else '此前已完成 · 时间未记录完整')
        song = catalog.get(chart)
        context = ' · '.join(filter(None, (song.name, song.difficulty))) if song else ''
        if item in BY_ID:
            context = '称号 · ' + BY_ID[item].name
        result.append(MemoryDisplay(number, name, date, description, context, companion))
    return tuple(result)
