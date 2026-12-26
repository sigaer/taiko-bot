"""Weekly and monthly letters and the list for the next outing. A quiet week needs no excuse."""
from .line import lines, staged

LINES = (
    *lines('week_letter_open', {
        'last_page': '新的一周已经开了头，先回看上一页。',
        'short_read': '上周的信写好了，不长，一首歌的工夫就能读完。',
    }, length=60),
    *lines('week_letter_open', {
        'drawer': '打开上周的抽屉，里面有 {charts} 张谱。',
        'best_first': '上周有 {charts} 张谱面留下了记录。先从最想讲的那件说起。',
        'on_desk': '这封信里，我想先说说练过的 {charts} 张谱。',
        'in_order': '展信好。上周的 {charts} 张谱，我按顺序读了一遍。',
    }, 'charts', length=60),
    *lines('week_letter_open', {
        'one_is_enough': '练习记在同一张谱上。一张也够写封信。',
        'just_one': '这一页的曲名只用写一遍。我给它留了整行。',
        'one_lead': '这张谱值得单独写封信。不知道你会先想起哪段？',
        'one_row': '留下记录的只有一张谱。我多看了它一会儿。',
    }, 'single', length=60),
    *lines('week_letter_open', {
        'write_anyway': '上周这边没有新记录。信照写，聊点别的。',
        'blank': '这一周没看到新记录。要不要去翻翻旧页？',
        'old_songs': '这封信里没有新成绩。那就聊聊老歌吧。',
    }, 'quiet', length=60),
    *lines('week_letter_open', {
        'one_row_title': '上周最想念给你听的一行，是《{title}》。',
        'keep_one': '如果上周只能留一首歌，我会留《{title}》。',
    }, 'title', length=60),
    *lines('week_letter_open', {'heavy': '这一页有 {golds} 枚金合格，我把它们写进信里了。'}, 'golds', length=60),
    *lines('week_letter_open', {'proud': '有 {goals} 项推荐目标打上了勾。先说说它们吧。'}, 'goals', length=60),
    *lines('week_letter_open', {'combo': '翻这页时看到了全连。写信时我特意留意了它。'}, 'combo', length=60),
    *lines('week_letter_open', {'late': '有记录晚些才到，我把信又理了一遍。'}, 'revised', length=60),
    *staged('week_letter_open', {
        3: {'partner': '搭档，上周的信写好了。废话不多，真的。'},
        5: {'cut': '写信时总想写长，删到只剩这些，都是真话。'},
        7: {'stack': '又到写信的时候了。一封封叠起来，就是我们的路。'},
        9: {'format': '信还是老格式。变的是里面的事。'},
    }, length=60),
    *lines('week_letter_close', {
        'not_more': '这周不用比上周多。挑一首想敲的，就算开头。',
        'shelf': '信就写到这儿。下次想练哪首，照样由你来挑。',
        'no_reply': '不用回信。选好下一首，我就当收到了。',
        'prelude': '祝你下一首歌，前奏一响就想动手。',
        'wax': '写完了。我收拾一下工作台，回见。',
        'no_debt': '下一首从哪儿开始都行，我都听着。',
        'next_topic': '下一封信写什么，由你敲的歌决定。',
        'wrist': '手腕记得放松。就写到这儿。',
        'signed': '真希奈，写于一堆谱子旁边。',
    }, length=60),
    *lines('week_letter_close', {
        'first_place': '要是还没主意，《{next_title}》可以排第一个。',
        'one_advice': '建议只有一条，《{next_title}》。不采纳也没关系。',
    }, 'next_title', length=60),
    *lines('week_letter_close', {'into_list': '《{next_title}》还差 {gap} 分，想练就放进下次清单。'}, 'next_title', 'gap', length=60),
    *staged('week_letter_close', {
        4: {'handwriting': '写完一看，我又在署名边上画了一面小鼓。'},
        5: {'no_formula': '末尾本来该祝你「再创佳绩」，太生分了，划掉。'},
        7: {'long_road': '信短，路长。下周见，或者下下周见。'},
        8: {'draft': '写给你的信我从来不打草稿。好吧，打一遍。'},
        10: {'you_know': '这回我就多写两字，谢谢。'},
    }, length=60),

    *lines('month_open', {
        'few_things': '一个月的事，我不逐条念了，只挑几件说。',
        'shape': '离远一点看，一个月的鼓点会连成形状。',
    }, length=60),
    *lines('month_open', {'spread': '把一个月的记录摊开，有 {charts} 张不同的谱。'}, 'charts', length=60),
    *lines('month_open', {'regular': '这一个月，《{title}》在记录里露面最多。'}, 'title', length=60),
    *lines('month_open', {'crowns': '这个月添了 {crowns} 顶皇冠，先从它们说起。'}, 'crowns', length=60),
    *lines('month_open', {
        'quiet': '这个月的记录还空着。我先把表格收起来。',
        'listen': '这月没有新成绩传来。我先合上记录，去听一会儿歌。',
        'white': '月报上还没写进练习。这页先留着，慢慢来。',
    }, 'quiet', length=60),
    *lines('month_open', {'sparse': '这个月的记录很短，几行就能读完。'}, 'sparse', length=60),
    *staged('month_open', {
        3: {'partner': '搭档，月报来了。字是我写的，数字是你敲的。'},
        5: {'official': '月报容易写出官腔，我尽量忍住。'},
    }, length=60),
    *lines('month_close', {
        'reference': '趋势只是参考，想敲哪首还是你说了算。',
        'carry': '月份翻过去了，喜欢的歌可以带走。',
        'put_down': '数字看完就放下，旋律可以留着。',
        'blank': '下个月的第一首，我先留白。',
    }, length=60),
    *lines('month_close', {'settled': '已经稳下来的地方，就不用再惦记了。'}, 'steady', length=60),
    *staged('month_close', {
        5: {'chart_hater': '看完了？那我们把表格收起来，说歌。'},
        7: {'desk': '月份会换，我们看谱的这张桌子不换。'},
        9: {'as_ever': '下个月也照旧，想来就来。'},
    }, length=60),

    *lines('checklist_empty', {
        'favourite': '清单空着，正好从喜欢的歌写起。',
        'one_warmup': '还没选歌。放一首热身，就够开张了。',
        'go_anyway': '空清单也能出门，到了再挑。',
        'look_goals': '一时想不出来的话，先去看看适用目标。',
    }),
    *staged('checklist_empty', {4: {'resisted': '清单空着。我忍住了，没替你写。'}}),
    *lines('checklist_done', {
        'put_away': '清单上的歌都有新记录了，可以收起来啦。',
        'retired': '一行一行都敲过了，这张清单功成身退。',
        'next_length': '全部走完！下一张想写几首，随你。',
        'continue': '清单上每张谱都有新记录。想换首新歌吗？',
    }, 'all'),
    *staged('checklist_done', {
        5: {'mine_never': '列出来的谱都敲过啦。真要我选最想听的，可得想一想。'},
        7: {'unwritten': '清单上的都练过了。下次要不要空着去选歌？'},
    }, 'all'),
    *lines('checklist_done', {
        'some': '清单上有 {done} 首有了新结果。',
        'rest_waits': '{done} 首已经响过了，剩下的不急。',
        'moved': '我在 {done} 首歌旁边记下了新成绩。',
    }, 'done'),
)
