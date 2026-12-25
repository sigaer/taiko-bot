"""Stable album page numbers and public copy, independent of achievement stages."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collection_catalog import BY_ID
from .presentation.models import MemoryDisplay


ENTRIES = {
    'practice': (1, '一起敲下的第一拍', '我们约好的第一项练习有了完成记录。', '还记得出发时的那一拍吗？我们的故事从这里开始。'),
    'score': (2, '比从前再多一点', '第一次在练习里刷新了自己的成绩。', '旧数字旁边，添上了一行新的。'),
    'specialist': (3, '为一项本领留的时间', '第一次完成专项练习。', '这一页，留给专项练习。'),
    'fc': (4, '一路连到最后', '第一次在皇冠练习中留下全连记录。', '从第一拍到最后一拍，你把它们接在了一起。'),
    'df': (5, '每一拍都刚刚好', '第一次在皇冠练习中留下全良记录。', '一整行都是良，我抄了两遍，确认没抄错。'),
    'week': (9, '这一周的四种节奏', '这一周，我们完成了至少四个方向的练习。', '翻翻这一周，原来我们试了这么多不同的东西。'),
    'achievement': (10, '练习送来的纪念', '第一件成就称号收进了背包。', '以后看见它，就想想一路练过的鼓点吧。'),
    'purchase': (11, '用星砂挑的礼物', '第一次用练习攒下的星砂换了一件收藏。', '这是你自己攒下、又亲手选中的礼物。'),
    'equip': (12, '戴上称号的那天', '第一次在主页戴上称号。', '看见主页上的称号，就知道这是你的故事。'),
}
for number, amount in enumerate((10, 30, 100), 6):
    ENTRIES[f'explore{amount}'] = (number, f'走过第 {amount} 张新谱', f'一起探索的不同新谱面达到 {amount} 张。',
                                   '曾经陌生的谱面，如今也有了你的足迹。')

ENTRIES.update({
    'goal': (13, '约好的，做到了', '第一次达成一项选好的练习目标。', '从选中它到打上勾，这一页我想留得久一点。'),
    'gold': (14, '第一枚金合格', '第一次以金合格完成练习目标。', '金色的小印章，端端正正盖在这里啦。'),
    'stretch': (15, '跨过挑战那一档', '第一次达成「挑战」档的目标。', '名字叫挑战的那一档，也被你敲开了。'),
    'long': (16, '等了很久的一拍', '第一次完成至少隔了 30 天的目标。', '从收到目标到打上勾，日历翻过了好几页。'),
    'clear': (17, '第一顶通关皇冠', '一起练习后，第一次记下新的通关。', '皇冠挂好了。旁边的位置，留给以后的歌。'),
    'gold10': (18, '十枚金合格', '以金合格完成的目标达到 10 项。', '排成一排看，亮得我都想数第二遍。'),
    'fc10': (19, '十首歌的全连', '一起记下全连皇冠的谱面达到 10 张。', '十条完整的连击线，都收在这一页了。'),
    'three_levels': (20, '三档齐鸣', '第一次在同一周达成轻松、适当、挑战三档目标。', '轻的、稳的、难的，合在一起也很好听。'),
    'three_golds': (21, '金色三重奏', '第一次在同一周让三张不同谱面拿到金合格。', '咚、咚、咔！三声金色的，刚好一小节。'),
    'two_weeks': (22, '下一周也有鼓声', '第一次连续两周留下练习记录。', '翻过一页日历，鼓声接上了。'),
    'full_week': (23, '装得满满的一周', '第一次走完一周的全部成长阶段。', '这一周的格子都填上了。歇一歇也很应该。'),
    'days10': (24, '一起练过的 10 天', '能确认日期的练习日累计达到 10 天。', '不用连着，加起来就是十天。'),
    'days30': (25, '一起练过的 30 天', '能确认日期的练习日累计达到 30 天。', '三十个有鼓声的日子，我都翻得到。'),
    'days100': (26, '一起练过的 100 天', '能确认日期的练习日累计达到 100 天。', '一百天的鼓点，叠起来有多厚呢？'),
    'met30': (27, '相识 30 天', '从真希奈开始记录那天算起，满 30 天。', '日历翻过一个月啦，以后也请多指教。'),
    'met100': (28, '相识 100 天', '从真希奈开始记录那天算起，满 100 天。', '第一百天，敲一下边框纪念：咔！'),
    'year1': (29, '相识一周年', '从真希奈开始记录那天算起，满一年。', '又是这个日子。想从哪首歌开始回看？'),
    'year2': (30, '相识两周年', '从真希奈开始记录那天算起，满两年。', '第二圈年轮，也画上小鼓的花纹。'),
    'year3': (31, '相识三周年', '从真希奈开始记录那天算起，满三年。', '三年的册子，翻起来已经有风了。'),
    'level10': (32, '成长等级 10', '成长等级第一次到达 10 级。', '两位数啦。回头看看第一页吧。'),
    'level20': (33, '成长等级 20', '成长等级第一次到达 20 级。', '走到这里，每一级都有练过的歌垫着。'),
    'level30': (34, '成长等级 30', '成长等级到达 30 级。', '最高的那一格到了。鼓声还可以继续。'),
    'bond3': (35, '练习伙伴', '羁绊等级第一次到达 3 级。', '以后挑歌，也可以喊上我。'),
    'bond5': (36, '值得信赖', '羁绊等级第一次到达 5 级。', '你选歌我打拍子，这个分工很顺手。'),
    'bond10': (37, '长久的陪伴', '羁绊等级到达 10 级。', '一起敲过这么多拍子，这页要好好收着。'),
    'letter': (38, '第一封回信', '收到真希奈写的第一封周信。', '写的时候改了两遍，希望读着顺口。'),
    'season': (39, '第一张季度纪念卡', '第一个 12 周的篇章收进了纪念册。', '一个季度，合上时声音很轻，里面很满。'),
    'checklist': (40, '清单上的歌都练过了', '第一次把下次出勤清单里的歌全部练到。', '一行一行划掉的声音，也像在打拍子。'),
    'wear': (41, '换上喜欢的样子', '第一次用上收藏里的装扮。', '衣橱门开了条缝，灯正好照在这一件上。'),
    'favorite': (42, '亲手收藏的一页', '第一次把一段个人回忆放进收藏。', '你挑中的这一页，我也想再看看。'),
    'share': (43, '分享出去的纪念', '第一次主动分享一张纪念卡。', '有想给人看的一页，真好。'),
    'reunion': (44, '和老歌重逢', '隔了至少半年，又留下同一张谱面的练习。', '前奏一响，手会不会先想起来？'),
    'debut': (45, '一鸣惊人', '有一张谱面，第一次打就取得金雅以上。', '第一声就这么响亮，我吓了一跳呢。'),
    'familiar': (46, '熟悉的旋律', '同一张谱面在至少 4 个自然周里有练习记录。', '这首歌的前奏，我已经能跟着哼了。'),
})


def when(stamp, item=''):
    """A time, a calendar day, or the week a reward belongs to. Nothing narrower than the evidence."""
    if stamp is not None:
        return datetime.fromtimestamp(stamp, ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M')
    scope, _, value = item.partition('/')
    if scope in ('day', 'week') and value.isdigit():
        day = datetime.fromtimestamp(int(value), ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d')
        return day + (' 起的那一周' if scope == 'week' else '')
    return '此前已完成 · 时间未记录完整'


def project_memories(rows, catalog):
    result = []
    for key, stamp, chart, item in rows:
        if key not in ENTRIES:
            continue
        number, name, description, companion = ENTRIES[key]
        date = when(stamp, item)
        song = catalog.get(chart)
        context = ' · '.join(filter(None, (song.name, song.difficulty))) if song else ''
        if item in BY_ID:
            context = '称号 · ' + BY_ID[item].name
        result.append(MemoryDisplay(number, name, date, description, context, companion))
    return tuple(result)
