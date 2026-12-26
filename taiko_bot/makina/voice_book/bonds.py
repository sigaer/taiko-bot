"""Growing familiar, looking back, and the letters that mark a season or a year."""
from .line import lines, staged


def _reached(level, texts):
    return lines('bond', {f'{level}.{key}': text for key, text in texts.items()}, 'level',
                 minimum=level, maximum=level)


LINES = (
    *lines('bond', {'closer': '我们的羁绊到 {level} 级啦。谢谢你让我记下这些练习。'}, 'level', issue='r20'),
    *_reached(2, {'name_tag': '羁绊 2 级。现在认你，我不用再看名牌了。',
                  'story': '羁绊 2 级。想听听我为什么不看名牌了吗？',
                  'you_again': '从「你好」到「又见面了」，羁绊 2 级。'}),
    *_reached(3, {'partner': '羁绊 3 级，可以正式叫你一声搭档了。',
                  'call': '羁绊 3 级了。想让我怎么叫你？去「称呼」里告诉我。',
                  'say_it': '羁绊 3 级。想听我说说练习习惯时，随时能打开提示。'}),
    *_reached(4, {'half_sentence': '羁绊 4 级。有些话我刚起头，后半句就不用讲了。',
                  'short_opening': '羁绊到 4 级，我们的开场白越来越短了。',
                  'jokes': '羁绊 4 级啦。以后开玩笑，我就不提前打招呼了。'}),
    *_reached(5, {'straight': '羁绊 5 级。以后我推得不好，你就直接换。',
                  'embarrassing': '羁绊 5 级。我出过的丑，也写进故事里了。',
                  'not_sure': '羁绊 5 级了。没把握的时候，我会老实说没把握。'}),
    *_reached(6, {'bring_up': '羁绊 6 级。聊到以前练的歌，我可有话说了。',
                  'old_pages': '羁绊 6 级。有些旧页，我觉得可以一起翻翻了。',
                  'faster': '羁绊 6 级啦。我找旧谱的手，比找新谱还快。'}),
    *_reached(7, {'we': '羁绊 7 级。说着说着，「你」和「我」就成了「我们」。',
                  'fewer': '羁绊 7 级。路走长了，话反而可以少说几句。',
                  'fingerprints': '羁绊 7 级了。有些曲名，读到一半我就想翻记录。'}),
    *_reached(8, {'letter': '羁绊 8 级。有封信写了很久，现在可以给你看了。',
                  'thanks': '羁绊 8 级。长的话放在信里，这里只说，谢谢你。',
                  'dare_rest': '羁绊 8 级。劝你歇会儿这种话，我也更敢说了。'}),
    *_reached(9, {'simple': '羁绊 9 级。约定很简单，想敲就来，想歇就歇。',
                  'not_full': '羁绊 9 级。以后的事不说满，鼓我会看好。',
                  'see_you': '羁绊 9 级了。「下次见」这三个字，说得很顺口了。'}),
    *_reached(10, {'extra': '羁绊 10 级。后面没有等级了，往后每一次都是加演。',
                   'outside': '羁绊 10 级。最后一段故事写好了，故事外面还长着呢。',
                   'first_don': '羁绊 10 级啦。谢谢你，搭档。很高兴能记到这一页。'}),

    *lines('level_up', {
        'adding': '升到 {level} 级！歌是你敲的，我只负责加法。',
        'honest': '成长 {level} 级了。今天先翻翻新解锁的东西？',
        'roll': '{level} 级了！来一段升级专用的连打，咚咚咚咚！',
        'underneath': '{level} 级。往下看，垫着的全是一首首歌。',
        'gift': '升到 {level} 级了。去「成长礼物」看看有没有新东西。',
        'bar': '经验条走到头，又从头开始。现在是 {level} 级。',
    }, 'level'),
    *lines('level_up', {
        'chapter': '{level} 级，这一级有专门的一章。去「故事」里翻翻看。',
        'landmark': '走到 {level} 级了，这里立着一块路牌，停下来看看。',
    }, 'level', 'milestone'),
    *lines('level_up', {
        'retired': '{level} 级，满级。经验条光荣退休，鼓还在上班。',
        'only_songs': '满级了。往后敲歌，就只为敲歌。',
    }, 'level', 'top'),
    *staged('level_up', {
        3: {'partner': '搭档升到 {level} 级，我这边的鼓先响了。'},
        5: {'means': '{level} 级。我先把数字写端正，再来说恭喜。'},
        8: {'unhurried': '{level} 级了。你不赶，我也不赶，刚好。'},
    }, 'level'),

    # A first recommendation can predate the first visit. Leap-day anniversaries can fall on March 1.
    *lines('anniversary', {'day': '日历又翻到这一页了。想不想挑一首歌来纪念它？'}, 'years', issue='r20'),
    *lines('anniversary', {
        'same_drum': '日历上，今天这一格我画了个圈。',
        'any_song': '{years} 周年快乐。今天敲哪首，都算纪念曲。',
    }, 'years'),
    *staged('anniversary', {
        4: {'hinge': '第 {years} 个周年了。今天这张书签，我想挑个特别的颜色。'},
        6: {'first_page': '{years} 周年。我把第一页又翻出来看了看。'},
        9: {'still_good': '{years} 年了。约定还作数，今天也作数。'},
        10: {'seat': '第 {years} 个周年。来，老位置。'},
    }, 'years'),

    *lines('recall', {
        'book': '翻到我们一起练过的这一页了。要不要再看看？',
        'sound': '这页还留着那首歌的鼓点。想和我一起翻翻吗？',
    }, 'memory', issue='r20'),
    *lines('recall', {
        'rustle': '旧页翻起来沙沙响，像鼓边轻轻碰了一下。',
        'both_ways': '回头看不耽误往前走。翻一页？',
        'other_things': '从前的记录隔段时间再看，会看出别的东西。',
        'drawer': '抽屉里随手一抽，就是我们的一段记录。',
    }, 'memory'),
    *lines('recall', {
        'thought_of': '忽然想起《{title}》那一页。',
        'stopped_at': '翻着翻着，停在了《{title}》。',
        'hear_prelude': '有些歌一看曲名就能听见前奏，比如《{title}》。',
    }, 'memory', 'title'),
    *lines('recall', {
        'then': '{when}，那时敲的是《{title}》。',
        'dated': '这一页写着{when}，《{title}》。',
    }, 'memory', 'title', 'when'),
    *lines('recall', {
        'lately': '{recent}敲过《{title}》。还想听这首吗？',
        'fresh_page': '翻开练习册就看到了。《{title}》，{recent}练过的。',
    }, 'memory', 'title', 'recent'),
    *staged('recall', {
        3: {'quiz': '搭档，考考你，这一页是哪首歌？答案就在旁边。'},
        5: {'secretly': '这一页，我想放慢一点读。听我讲讲？'},
        7: {'looked_like': '我们走过的路，有一段是这个样子的。'},
        8: {'slower': '有些页我会翻得慢一点。这就是其中一页。',
            'more_words': '这页的数字我读得快，想说的话倒要想一想。'},
        10: {'no_guide': '这一页不用讲解了。看就好。'},
    }, 'memory'),
    *staged('recall', {
        6: {'still_have': '还记得《{title}》吗？那一次的记录，我还留着。',
            'ask_for_it': '我替旧记录问一句，《{title}》还想再敲敲看吗？'},
        9: {'same_later': '《{title}》这一页，过多久翻开都还是它。'},
    }, 'memory', 'title'),

    # A card speaks about its own kind of moment first. The plain lines suit every card.
    *lines('memory_card', {
        'within_reach': '这张卡放在顺手的地方，想看时一伸手就有。',
        'one_song': '卡片不大，刚好装下一首歌。',
        'your_sound': '数字写在上面，鼓声得你自己记着。',
        'the_rest': '我知道的都写在这里了。剩下的，是你的。',
        'pause': '这一拍，我替时间按了暂停。',
        'folded': '我在这页折了个小角，下次一翻就到。',
        'smudge': '曲名和成绩都有了。还有些事，只有敲过这张谱的人知道。',
        'slot': '它在架子上有自己的格子，连标签都贴好了。',
        'sticker': '本来想贴张贴纸，怕挡住曲名，忍住了。',
        'new_pen': '这张谱要是哪天又想敲了，来这儿找我。',
        'humming': '看完这张卡，我也想听听这首歌。',
        'closing': '合上以前，我在桌边轻轻敲了两下，咚、咔。',
        'thick': '卡纸挑了厚的，经得起翻。',
        'tea': '茶喝完了，这张也刚好写完。',
        'neighbours': '夹进谱夹之前，我把曲名又念了一遍。',
        'volume': '想起这首歌的时候，第一句冒出来的会是哪一句？',
        'crooked': '谱面上哪段最有意思？这个光看成绩可猜不着。',
    }),
    *lines('memory_card', {
        'two_sides': '至少隔了 {days} 天。一面写开头，一面写结尾。',
        'slowly': '至少 {days} 天，写下来也只占一行。',
    }, 'days'),
    *lines('memory_card', {
        'stairs': '有记录的进展是 {steps} 次。台阶就是这么来的。',
        'one_direction': '看得见的脚步有 {steps} 次，都朝着同一个方向。',
    }, 'steps'),
    *lines('memory_card', {'still_open': '这张卡还没写完。剩下的 {gap} 分，空着也好看。'}, 'approach', 'gap'),
    *lines('memory_card', {'crossed_off': '原本定好的事，在这里做到了。',
                           'big_tick': '勾打得太大，出格了。就这样吧，挺精神。',
                           'changed_rows': '它从目标那一排，搬到了回忆这一排。'}, 'goal'),
    *lines('memory_card', {'old_drawer': '旧目标抽屉里的那张纸，现在夹在这张卡后面。',
                           'calendar': '收到目标时的那页日历，早就翻过去了。'}, 'long'),
    *lines('memory_card', {'on_the_back': '旧的最佳没擦掉，我用铅笔抄在背面了。'}, 'pb'),
    *lines('memory_card', {'page_one': '第一页总要写得端正些，我练了两遍字。',
                           'where_from': '以后问起从哪儿开始，就翻这一张。'}, 'first'),
    *lines('memory_card', {'months': '前后的记录相距至少 {months} 个月，还能认出这首吧。'}, 'reunion', 'months'),
    # A date card has no song on it, so only these may speak there.
    *lines('memory_card', {'date_only': '这张卡没有曲名，只有一个日子。',
                           'both_count': '敲鼓的日子和没敲的日子，都算在里面了。'}, 'day'),
    *lines('memory_card', {'together': '从第一条记录算起，已经 {together_days} 天了。'}, 'day', 'together_days'),
    *lines('memory_card', {'years': '{years} 周年。日历换过，这张卡不换。'}, 'day', 'years'),
    *lines('memory_card', {
        'at_first_sight': '第一面就这么投缘，难得。',
        'kept_whole': '头一回敲这张谱的样子，好好留在这里了。',
    }, 'debut'),
    *lines('memory_card', {
        'met_again': '半年以前也练过它。同一首歌，又见面了。',
        'old_book': '两条记录之间有半年了。翻到这儿，又想起这张谱。',
    }, 'reunion'),
    *lines('memory_card', {
        'between': '旧最佳和新最佳之间，是 {delta} 分的路。',
        'past_self': '这张卡记的，是超过自己的那 {delta} 分。',
        'ruler': '拿尺子比了比，新旧两行之间，正好放得下 {delta} 分。',
    }, 'delta'),
    *lines('memory_card', {
        'unbroken': '一条没断过的线，就留在这张卡上。',
        'every_note': '全连。我给这页画了一根从头到尾的长线。',
        'off_the_page': '连击线画到纸边，差点画到桌子上。',
    }, 'combo'),
    *lines('memory_card', {'journey': '从最早的记录到这次全连，这首歌走完了一圈。'}, 'journey'),
    *lines('memory_card', {'no_extra': '全良的卡片，我特意没写多余的话。'}, 'perfect'),
    *lines('memory_card', {'above_line': '通关的皇冠，我帮你记在曲名旁边。'}, 'clear'),
    *lines('memory_card', {'corners': '金合格的卡片，我把边角都对齐了。',
                           'ink': '金色印泥我省着用，这一下倒是盖得很足。',
                           'glare': '金色会反光，看的时候稍微侧一点。'}, 'gold'),
    *lines('memory_card', {
        'neighbour': '一周一周翻过去，有 {weeks} 周都碰上了这首。',
        'keeps_coming': '至少 {weeks} 周里，它都在记录里露过面。',
    }, 'weeks'),
    *lines('memory_card', {'same_day': '翻日历翻出来的。往年的今天，就是这一页。'}, 'today'),
    *staged('memory_card', {
        5: {'rewrote': '这张卡上的话我改了两遍，最后还是写得很短。'},
        8: {'take_along': '要是只能带走几张，我会犹豫很久。这张在里面。'},
        10: {'no_caption': '不题字了。你一看就懂。'},
    }),

    *lines('compare', {
        'table': '把起点和现在摆在一张桌上，它们自己会聊天。',
        'fair': '我只比能比的。同一张谱，前后两次。',
        'from_afar': '天天看不出来的变化，隔远了才显形。',
    }),
    *lines('compare', {'then_now': '{charts} 张谱都有前后两次记录。变没变，一对就知道。'}, 'charts'),
    *lines('compare', {'two': '前一次 {before}，后一次 {after}。中间那段路是你的。'}, 'before', 'after'),
    *lines('compare', {'same_song': '同一首《{title}》，两次记录放在一起，才有意思。'}, 'title'),
    *lines('compare', {'apart': '前后差了 {delta} 分，两张纸并排一放就看得见。'}, 'delta'),
    *lines('compare', {'level': '分数没变。前后两行里，还有别的变化。'}, 'flat'),
    *staged('compare', {
        5: {'dont_mind': '早先那一行，别嫌弃它。没有它，就没得比。'},
        8: {'no_comment': '两行放在一起，我就不插话了。'},
    }),

    *lines('season_open', {
        'unfinished': '这一章还在写，先看看写到哪儿了。',
        'twelve': '一章十二周，足够认识几首新歌。',
    }, length=60),
    *lines('season_open', {
        'named': '翻开{chapter}，哪一页最想多看一眼？',
        'colour': '{chapter}是什么音色，敲着敲着就知道了。',
    }, 'chapter', length=60),
    *lines('season_open', {'so_far': '写到现在，这一章里有 {charts} 张谱。'}, 'charts', length=60),
    *staged('season_open', {
        5: {'no_outline': '我没写大纲。写成什么样，看你敲什么歌。'},
        8: {'own_shape': '我们不赶，让它自己长成一章。'},
    }, length=60),
    *lines('season_close', {
        'full_stop': '这一章的句号，我点在最后那一拍上。',
        'true': '这一章收进纪念卡里了，想翻的时候再打开。',
    }, length=60),
    *lines('season_close', {'last_page': '{chapter}写到最后一页了。合上之前，再看一眼。'}, 'chapter', length=60),
    *lines('season_close', {'bound': '这一章有 {weeks} 周留下了记录，我都装订好了。'}, 'weeks', length=60),
    *lines('season_close', {'white': '这一章写得疏，字和字之间都透着风。'}, 'quiet', length=60),
    *staged('season_close', {
        6: {'bookmark': '我在这章夹了张书签，以后好找。'},
        9: {'same_seat': '这章写完了。下一页想从哪首歌开始？'},
    }, length=60),

    *lines('anniversary_letter', {
        'read_long': '从能找到的第一条记录读起，我读了很久。',
        'only_true': '写这封信的时候，我把这一年的记录重新读了一遍。',
    }, length=60),
    *lines('anniversary_letter', {
        'one_page': '到第 {years} 个周年了。我想先说声谢谢。',
    }, 'years', length=60),
    *lines('anniversary_letter', {'recognise': '这一年有 {charts} 张谱留下过记录，我一张一张认过去。'}, 'charts', length=60),
    *lines('anniversary_letter', {'begins_with': '最早找得到的那首歌，是《{title}》。信就从它开始。'}, 'title', length=60),
    *lines('anniversary_letter', {'missing_pages': '最早那几页记得不全，我从能读到的地方写起。'}, 'partial', length=60),
    *lines('anniversary_letter', {'few': '这一年的练习记了几行。能把它们寄给你，我就很开心。'}, 'sparse', length=60),
    *staged('anniversary_letter', {
        7: {'shallow': '这封信我改了好几遍，怕写浅了。'},
        9: {'stops': '又到写信的日子了。每次落笔，先想到的都是你的选曲。'},
        10: {'still_partner': '写到这里，抬头那一行，我还是想写「搭档」。'},
    }, length=60),
)
