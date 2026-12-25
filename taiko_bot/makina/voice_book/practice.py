"""Before, during and between sessions. A missing breakthrough is never described as a failure."""
from .line import lines, staged

LINES = (
    # Advice that holds for any chart. A tip about this chart would need evidence nobody has.
    *lines('before_session', {
        'opener': '出发前先定一首热身曲，到了鼓前就不用犹豫。',
        'three': '下次带三首去就够了。一首热手，一首想练，一首想敲。',
        'bag': '鼓棒、毛巾、水。剩下的交给曲单。',
        'on_the_way': '路上先把要练的歌听两遍，手会记得。',
        'one_part': '目标太大的话，先只盯一段。那一段敲顺了也算收获。',
        'watch_hands': '难段先想好怎么换手，再想怎么敲快。',
        'exhale': '长串前面那半拍，记得吐气。',
        'loose_roll': '连打开始前手先放松，绷着反而敲不快。',
        'balloon': '气球别抢，把前一个音符敲完再转过去。',
        'odd_run': '交互敲完一串单数，下一串起手会换边。先想好哪只手落。',
        'five': '五连拆成三加二来听，落点就清楚了。',
        'where_ok': '想涨分，先看「可」落在哪一段，再谈速度。',
        'gauge': '冲通关的歌，留力气给后半段。魂槽看的是最后。',
        'branch': '谱面分歧看的是前面那段的表现，那几小节值得多听。',
        'scroll': '到了先确认滚动速度，别让音符催着你走。',
        'half_minute': '两首之间歇半分钟，第二首会稳得多。',
        'third_time': '同一首敲到第三遍还不顺，就换一首，回头再来。',
        'drums_first': '机厅吵的时候，先抓住歌里的鼓组，旋律会慢慢浮出来。',
        'last': '最后一首留给喜欢的歌，回家路上好哼。',
        'result_screen': '敲出喜欢的成绩，结算画面可以多看两秒。',
        'empty_list': '没有非练不可的歌。空着手去，到了再挑也行。',
        'one_goal': '一次带一个小目标就好，带多了鼓棒会重。',
        'look_ahead': '红蓝交替密的地方，眼睛往前放半小节。',
        'rim_reach': '咔总是漏的话，看看站位，也许只是离鼓边远了点。',
        'record_self': '拿不准哪里慢了，录一段自己的鼓声听听，很诚实的。',
    }),
    *lines('before_session', {
        'ok_to_good': '离{line}差 {gap} 分。先把「可」敲成「良」，比冲速度划算。',
        'listen_gap': '还差 {gap} 分。出发前把拿不准的那段听熟一点。',
    }, 'gap', 'line'),
    *lines('before_session', {
        'first_slot': '《{title}》摆在第一格了。想从别的开始也行。',
        'hear_title': '出发前把《{title}》听一遍，手会先认出来。',
    }, 'title'),
    *staged('before_session', {
        3: {'cold_wrist': '搭档的建议，手腕没热开，先别碰难谱。',
            'no_rush': '你练你的，成绩什么时候送来都行。'},
        4: {'pretend': '你负责敲。你说「再来一首」的时候，我负责装没听见。'},
        5: {'skip_mine': '我推的那首要是不对胃口，跳过就好，我不记仇。'},
        6: {'second_song': '难的那张放第二首。第一首别跟自己较劲。'},
        7: {'said_all': '出门前的话我都说过啦。玩得开心。'},
        8: {'only_one': '想练的只有一首，就只练那一首。我懂。'},
        9: {'go': '去吧。回来给我看看记录，或者什么都不看。'},
        10: {'usual': '老样子，路上听歌，到了敲鼓。'},
    }),

    # A verified new play without a verified breakthrough beside it.
    *lines('practice', {
        'heard': '又记下一段练习。哪一小节最想再敲一遍？',
        'breath': '这一段练习收好啦。接下来，听一首慢一点的也好。',
    }, 'play', issue='r20'),
    *lines('practice', {
        'into_hands': '多了一次记录。敲过的谱，会慢慢长进手里。',
        'practised': '这次没有别的大字要写，只写「练过」。',
        'ears': '敲过一遍，耳朵总会多记住几小节。',
        'counts': '一次练习不必都有新纪录。敲过，就算数。',
        'shelved': '曲名我收好了，以后回看找得到。',
        'which_part': '哪一段最想重来？下次可以只盯那一段。',
        'switch_hands': '换手的地方要是别扭，下回放慢听一次再敲。',
        'can_hum': '敲完还能哼出那段咚咔的话，已经赚到了。',
        'cluster': '判定里有「可」没关系，看看它们是不是挤在同一段。',
        'rest_hands': '练过一轮了。手歇着，耳朵还可以继续听。',
        'other_beat': '接下来换首节奏不一样的，手会谢谢你。',
        'map': '有的谱第一遍只够认路，再敲才开始好玩。',
        'closer': '这张谱，又往熟悉的那边挪了一点。',
        'plain': '收到，记好了。',
        'half_song': '副歌要是敲得痛快，下次可以就为它再来一遍。',
    }, 'play'),
    *staged('practice', {
        2: {'read_fresh': '每次新记录，我都从曲名开始认真读。'},
        3: {'filed': '搭档，这次归档完毕。',
            'you_know': '练得顺不顺，你手里有数。我只管记。'},
        4: {'not_surprised': '记好啦。你要是想再来一次，我一点也不意外。'},
        5: {'look_closer': '没有新纪录可喊的时候，我看得反而更仔细。'},
        6: {'our_way': '敲一遍，记一笔。我喜欢这种平常的时候。'},
        7: {'no_occasion': '不用等大成绩才叫我。这样的记录我也爱收。'},
        8: {'same_drawer': '普通的一次练习，也和皇冠放在同一个抽屉里。'},
        9: {'drum_said': '练过就好。剩下的话，鼓都替我说了。'},
        10: {'beside': '收好了。下一次的，也放在它旁边。'},
    }, 'play'),

    # A new play is on record and the goal is still open.
    *lines('not_yet', {
        'reserved': '这次记下了，离{line}还差 {gap} 分。这张谱给你留着。',
        'no_deadline': '{line}还没亮，差 {gap} 分。不急着补上。',
        'cluster': '还有 {gap} 分。先找找「可」扎堆的那几小节。',
        'air': '差 {gap} 分。接着磨可以，换首歌透口气也可以。',
        'one_part': '离{line}还有 {gap} 分，说不定只藏在一小段里。',
        'where_it_was': '目标还在原地，{gap} 分，什么时候接都行。',
        'honest': '说实话，还差 {gap} 分。不过这条路已经认得了。',
        'listen_twice': '差的 {gap} 分先放一放，把难的那段听两遍再说。',
        'tired': '剩 {gap} 分。手要是酸了，就别跟它耗了。',
    }, 'play', 'gap', 'line'),
    *lines('not_yet', {
        'both': '练过，还没达成。两件事我都如实记下了。',
        'open': '这项目标还开着，没有截止日期。',
        'other_song': '目标先放这儿。去敲首别的，回来也许就顺了。',
    }, 'play', 'target'),
    *staged('not_yet', {
        3: {'split': '搭档，还有 {gap} 分。下次要不要拆开练？'},
        5: {'sleep': '直说吧，硬冲这 {gap} 分，不如先睡一觉。'},
        6: {'keeps': '还差 {gap} 分。目标放得住，我们也放得住。'},
        8: {'stubborn': '这张谱脾气倔。还差 {gap} 分，我们耗得起。'},
        10: {'fine': '还有 {gap} 分。嗯，不急。'},
    }, 'play', 'gap', 'line'),

    *lines('near', {
        'tap': '离{line}还差 {gap} 分。我陪你把这段再听一遍？',
        'close': '还差 {gap} 分就到{line}啦。下次想接着试吗？',
        'small': '{line}就在前面，还差 {gap} 分。先找准节奏吧。',
    }, 'gap', 'line', issue='r20'),
    *lines('near', {
        'few_notes': '只差 {gap} 分，就是几个「可」变成「良」的事。',
        'visible': '{gap} 分。{line}已经看得见了。',
        'finish': '想收个尾的话，下面这张离{line}只有 {gap} 分。',
        'roll': '差 {gap} 分。谱里要是有连打，多敲几下也能帮上忙。',
        'as_usual': '越近越容易急。{gap} 分，照平时那样敲就行。',
        'itch': '差 {gap} 分的歌，放着也不坏，想起来手会痒。',
        'dont_rush': '开头别抢，{line}在后头呢，还差 {gap} 分。',
        'handle': '还差 {gap} 分，门把手都摸到了。',
        'deep_breath': '{gap} 分的距离。深呼吸一次，再选它。',
        'one_bar': '算下来，{gap} 分还不到一小节的分量。',
    }, 'gap', 'line'),
    *staged('near', {
        3: {'knock': '搭档，这张还差 {gap} 分。先热手，再去敲门。'},
        4: {'hush': '{gap} 分。我先不说话，免得你分心。'},
        5: {'counting': '偷偷说，这 {gap} 分我也在数。'},
        7: {'you_know': '只剩 {gap} 分。怎么敲，你比我清楚。'},
        9: {'open_it': '{gap} 分。门在那儿，想推的时候再推。'},
    }, 'gap', 'line'),

    # The same frozen goal at two verified points. `before` is the earlier gap.
    *lines('attempts', {
        'now_only': '之前还差 {before} 分，现在只差 {gap} 分。下次还想继续吗？',
        'closer': '从差 {before} 分到差 {gap} 分。同一个目标，近了一截。',
        'shrinking': '{before}，然后是 {gap}。这串数字，我喜欢看它变小。',
        'whetstone': '同一张谱，分差从 {before} 磨到了 {gap}。',
        'you_moved': '目标没换地方，是你走近了。{before} 分，变成 {gap} 分。',
        'filled': '{before} 分的沟，填到只剩 {gap} 分。',
        'side_by_side': '{before} 和 {gap}，两次的分差并排放，一眼就看明白了。',
        'halfway': '还没到，但已经不是原来那个 {before} 分了。现在是 {gap}。',
    }, 'before', 'gap'),
    *lines('attempts', {
        'steps': '有记录的进展已经 {steps} 次了，还差 {gap} 分。',
        'same_way': '{steps} 次记录，次次往前。剩 {gap} 分。',
    }, 'steps', 'gap'),
    *staged('attempts', {
        3: {'evidence': '搭档，{before} 变 {gap}。谁说没进步，我拿这个给他看。'},
        5: {'unsure': '说实话，差 {before} 分那会儿我也没底。现在只剩 {gap} 分。'},
        6: {'remember': '还记得差 {before} 分的时候吗？这张谱现在只差 {gap} 分了。'},
        8: {'kept': '从 {before} 到 {gap}，前后两张记录我都留着。'},
        10: {'yours': '{before}。{gap}。剩下的你来写。'},
    }, 'before', 'gap'),

    # Only choices the player made and counts with evidence. Never a guess about taste or effort.
    *lines('habit', {
        'count': '我数了数，这周有 {charts} 张不同的谱留下记录。',
        'own_touch': '{charts} 张谱，就有 {charts} 种手感。这周的曲单挺热闹。',
        'go_back': '这周排到第 {charts} 张谱了。要不要回头再敲一遍最顺的？',
        'mixed_plate': '这周 {charts} 张不同的谱，拼起来像一盘什锦。',
    }, 'charts', minimum=3),
    *lines('habit', {
        'split': '你把练习方向放在{direction}上。难段先拆短，再连起来。',
        'may_change': '方向定的是{direction}。腻了随时改，我不劝。',
        'eye': '你选了{direction}，我看谱时就先往那边看。',
    }, 'direction', minimum=3),
    *lines('habit', {
        'recent_weeks': '最近四周，有 {weeks} 周练过{practised}专项。',
        'insert': '最近{practised}练得多。偶尔插一首别的，回来会更清楚。',
    }, 'practised', 'weeks', minimum=3),
    *lines('habit', {
        'old_friend': '《{title}》至少在 {weeks} 周里都有记录，算老朋友了。',
        'meet_again': '翻记录时常碰见《{title}》，至少 {weeks} 周都有它。',
        'neighbour': '至少 {weeks} 周都敲过《{title}》。它大概也认得你的鼓声了。',
    }, 'title', 'weeks', minimum=3),

    *lines('full', {
        'stars': '这周的基础奖励已满。想追的目标，还是可以接着练。',
        'enough': '本周的基础奖励都拿到了。接下来，挑你自己想敲的吧。',
    }, 'full', issue='r20'),
    *lines('full', {
        'free': '基础奖励这周领完了。剩下的时间，怎么敲都行。',
        'other_account': '基础奖励到顶了，目标奖励是另一本账。',
    }, 'full'),
    *lines('trio', {
        'three': '三张不同谱面都拿到了金合格。三重奏，合上啦！',
        'rhythm': '三枚金合格，来自三张不同的谱。咚、咚、咔！',
    }, 'trio', issue='r20'),
    *lines('trio', {
        'three_ways': '金色三重奏完成！三张谱，三种亮法。',
    }, 'trio'),
    *staged('trio', {5: {'antenna': '第三枚金合格落定，我耳机上的天线都竖直了。'}}, 'trio'),
    *lines('levels', {'scale': '从轻松到挑战，三档都齐了。好丰富的一周！'}, 'levels', issue='r20'),
    *lines('levels', {
        'chord': '三档齐鸣！高低音都有了，才像一首曲子。',
        'ladder': '三级台阶都踩过一遍，这周走得很匀。',
    }, 'levels'),
    *lines('last_gold', {
        'new': '还差一张不同谱面的金合格。想看看哪首合适吗？',
        'pair': '这周已有两张谱拿到金合格。第三张，挑喜欢的就好。',
        'beat': '三重奏还空着一个位置。第三张想选哪张不同的谱？',
    }, 'two_golds', issue='r20'),
    *lines('last_gold', {
        'other_chart': '两枚金合格到手，还差的那枚得来自另一张谱。',
        'last_voice': '三重奏还差最后一个声部，换张谱来唱。',
    }, 'two_golds'),
    *lines('last_level', {
        'choice': '还差「{missing}」这一档。想试试看，还是换首熟悉的歌？',
        'note': '三档里只剩「{missing}」了。按你的节奏来就好。',
    }, 'missing', issue='r20'),
    *lines('last_level', {
        'sounded': '「{missing}」档还空着，另外两档都响过了。',
        'one_sound': '还差「{missing}」这一声，三档就齐了。',
    }, 'missing'),
)
