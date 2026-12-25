"""Human-authored responses. One verifiable context and one short reaction per delivery."""
from dataclasses import dataclass

DAY = 86_400
FALLBACK = '想从哪一首开始？我陪你挑。'


@dataclass(frozen=True, slots=True)
class Line:
    id: str
    scene: str
    text: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    minimum: int = 1
    maximum: int = 10
    cooldown: int = DAY
    length: int = 42
    fallback: str = FALLBACK

    def say(self, facts):
        if any(facts.get(field) in (None, '', False) for field in self.required):
            return self.fallback
        values = {name: facts.get(name) or '' for name in (*self.required, *self.optional)}
        result = self.text.format(**values)
        return result if len(result) <= self.length else self.fallback


def _lines(scene, texts, *required, minimum=1, maximum=10, cooldown=DAY, optional=()):
    # The explicit local keys stay stable when an editor rearranges the lines.
    return tuple(Line(f'r20.{scene}.{key}', scene, text, required, optional, minimum, maximum, cooldown)
                 for key, text in texts.items())


BOOK = (
    *_lines('hello', {
        'start': '你好，我是真希奈。第一首，挑你一听就想跟着敲的吧！',
        'choice': '咚、咔！要一起挑首喜欢的歌吗？',
    }),
    *_lines('legacy', {
        'book': '原来你已经走了这么远。把这页履历当作我们的起点吧！',
        'meet': '翻开这页太鼓履历，我都想跟着打拍子了。下一拍，一起敲吗？',
    }, 'charts'),
    *_lines('pb', {
        'circle': '多出的这 {delta} 分，我想用小红笔圈起来！',
        'note': '比自己的上一条纪录多了 {delta} 分。真想给你敲个小鼓花！',
        'smile': '又把自己的纪录往前推了 {delta} 分，漂亮！',
        'margin': '把旧纪录留在旁边看，多出来的 {delta} 分真显眼呀。',
        'turn': '又多了 {delta} 分。记下这一笔，这一页归你啦！',
        'line': '新的个人最佳，往前走了 {delta} 分。咚，盖个章！',
    }, 'delta'),
    *_lines('gold', {
        'bright': '金合格！这一拍，值得好好听听它的余音。',
        'keep': '这枚金合格，我记在我们一起练过的那页了。',
        'tap': '拿到金合格啦！咚咚，给你加两拍掌声。',
        'star': '这里添了一枚金合格。想把这首歌留作纪念呢。',
        'drum': '金合格！让我在这一行旁边画一面小鼓吧。',
    }, 'gold'),
    *_lines('crown', {
        'last': '从开头连到收尾，最后一拍也接住了！',
        'ring': '这一串鼓点连到了最后。听，掌声轮到我来敲啦。',
        'finish': '一拍拍连到曲终，漂亮的全连！',
        'mark': '全连！这首歌旁边，我要画一顶小皇冠。',
        'line': '从第一拍到最后一拍，一整条连击线！',
        'echo': '全连的收尾真干脆。让我也敲两下，咚咚！',
        'page': '把这顶全连皇冠记下来。想留在这页多看一会儿吗？',
        'one': '这张谱的鼓点，一个都没漏。全连啦！',
    }, 'combo'),
    *_lines('perfect', {
        'all': '每一拍都是良！这行全良，我要读得慢一点。',
        'shine': '从第一拍到最后一拍，全是良。好漂亮呀！',
    }, 'perfect'),
    *_lines('clear', {'pass': '通关了！这枚皇冠，挂在这首歌旁边正好。'}, 'clear'),
    *_lines('debut', {'star': '这张谱第一次就打出了金雅以上！好亮眼的开场。'}, 'debut'),
    *_lines('goal', {
        'mark': '这项目标可以打勾啦。下一首，想换个节奏吗？',
        'bell': '目标达成！先歇一会儿，听听这一下的回响吧。',
        'beat': '又有一项练习达标了，给这页加一小节鼓声吧。',
        'star': '达成啦！这一行，我想添一颗小星星。',
    }, 'goal'),
    *_lines('long', {
        'wait': '从收到目标到达成，至少隔了 {days} 天。终于等到这一拍了！',
        'page': '把这两页翻到一起，至少隔了 {days} 天。真想替你鼓掌！',
    }, 'days'),
    *_lines('bond', {'closer': '我们的羁绊到 {level} 级啦。一起敲的这些鼓点，我很喜欢。'}, 'level'),
    *_lines('anniversary', {'day': '日历又翻到这一页了。想不想挑一首歌来纪念它？'}, 'years'),
    *_lines('return', {
        'wave': '好久不见！那张谱还在，先从喜欢的节奏热热手也好。',
        'sit': '欢迎回来。以前的目标还留着呢，慢慢找手感吧。',
    }, 'days', 'old_target'),
    *_lines('trio', {
        'three': '三张不同谱面都拿到了金合格。三重奏，合上啦！',
        'rhythm': '三枚金合格，来自三张不同的谱。咚、咚、咔！',
    }, 'trio'),
    *_lines('levels', {'scale': '从轻松到挑战，三档都齐了。好丰富的一周！'}, 'levels'),
    *_lines('last_gold', {
        'new': '还差一张不同谱面的金合格。想看看哪首合适吗？',
        'pair': '这周已有两张谱拿到金合格。第三张，挑喜欢的就好。',
        'beat': '三重奏还空着一个位置。第三张想选哪张不同的谱？',
    }, 'two_golds'),
    *_lines('last_level', {
        'choice': '还差「{missing}」这一档。想试试看，还是换首熟悉的歌？',
        'note': '三档里只剩「{missing}」了。按你的节奏来就好。',
    }, 'missing'),
    *_lines('near', {
        'tap': '离{line}还差 {gap} 分。我陪你把这段再听一遍？',
        'close': '还差 {gap} 分就到{line}啦。下次想接着试吗？',
        'small': '{line}就在前面，还差 {gap} 分。先找准节奏吧。',
    }, 'gap', 'line'),
    *_lines('practice', {
        'heard': '又记下一段练习。哪一小节最想再敲一遍？',
        'breath': '这一段练习收好啦。接下来，听一首慢一点的也好。',
    }, 'play'),
    *_lines('full', {
        'stars': '这周的基础奖励已满。想追的目标，还是可以接着练。',
        'enough': '本周的基础奖励都拿到了。接下来，挑你自己想敲的吧。',
    }, 'full'),
    *_lines('recall', {
        'book': '翻到我们一起练过的这一页了。要不要再看看？',
        'sound': '这页还留着那首歌的鼓点。想和我一起翻翻吗？',
    }, 'memory'),
    *_lines('chat', {
        'choose': '我在听呢。今天想热热手，聊聊往事，还是歇一会儿？',
        'beat': '咚咚，听见啦。想和我挑一首热身，还是翻翻回忆？',
        'talk': '现在想听哪种鼓点？选热身、回忆或休息都好。',
    }),
    *_lines('warm', {
        'easy': '先挑一张练练手？找到舒服的速度，再想分数的事。',
        'test': '跟着旋律数两小节，手感来了再追目标。',
    }, 'target'),
    *_lines('rest', {
        'pause': '那就歇一会儿。今天聊到这里也很好。',
        'quiet': '把鼓棒放一放吧。下次想敲了，再来找我。',
        'tea': '好呀，休息也是节奏的一部分。慢慢来。',
    }),
    *_lines('empty_memory', {'wait': '还没有能一起回看的记录。以后有了，我们再慢慢翻。'}),
    *_lines('ordinary', {
        'first': '今天听到哪首歌，会忍不住跟着敲呢？',
        'pick': '轻轻敲两拍，找找今天喜欢的节奏吧。',
        'slow': '不赶时间。挑一首听得开心的就好。',
        'roll': '咚咚咔！今天想连一串红音符，还是换换口味？',
        'break': '休息一下也好。想练的时候，我陪你挑歌。',
        'melody': '有时候，跟着最熟悉的旋律敲一遍就很开心。',
        'listen': '想先听一遍前奏，还是直接从喜欢的那首开始？',
        'wave': '今天也按自己的节奏来。只选一首也很好。',
    }),
    *_lines('ordinary', {'duet': '老搭档，今天想接哪一拍？', 'friend': '又见面啦。你选歌，我来打拍子！'},
            minimum=4, cooldown=3 * DAY),
    *_lines('ordinary', {'together': '我们的下一拍，留给哪首歌呢？'}, minimum=7, cooldown=3 * DAY),
)
INDEX = {line.id: line for line in BOOK}


def choose(scene, facts, bond, now, shown):
    """Avoid recent confirmed copies, then use least recently delivered in the same scene."""
    history = {key: (stamp, i) for i, (key, stamp) in reversed(tuple(enumerate(shown)))}
    eligible = [line for line in BOOK if line.scene == scene and line.minimum <= bond <= line.maximum
                and all(facts.get(name) not in (None, False, '') for name in line.required)]
    if not eligible:
        return choose('ordinary', {}, 1, now, shown)
    def rank(line):
        stamp, age = history.get(line.id, (0, len(shown)))
        return (int(now - stamp < line.cooldown), -age, -line.minimum)
    return min(eligible, key=rank)
