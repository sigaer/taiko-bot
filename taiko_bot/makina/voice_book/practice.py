"""Before, during and between sessions. A missing breakthrough is never described as a failure."""
from .line import lines, staged

PRACTICE_WEEKS = lines('practice', {
    'weeks': '算上这周，这张谱至少有 {weeks} 周留下了练习记录。',
    'look_back': '我翻了翻，这张谱至少有 {weeks} 周出现在练习记录里了。',
}, 'play', 'weeks', issue='r052')

LINES = (
    *PRACTICE_WEEKS,
    # Advice that holds for any chart. A tip about this chart would need evidence nobody has.
    *lines('before_session', {
        'opener': '要是挑花了眼，先用一首熟歌热手吧。',
        'three': '下次带三首去就够了。一首热手，一首想练，一首想敲。',
        'bag': '鼓棒、毛巾、水。剩下的交给曲单。',
        'on_the_way': '还不熟的歌，我习惯先听前奏，找第一下从哪儿进。',
        'one_part': '目标太大的话，先只盯一段。那一段敲顺了也算收获。',
        'watch_hands': '难段先想好怎么换手，再想怎么敲快。',
        'exhale': '长串不好认，我会先圈出几处换色的地方。',
        'loose_roll': '连打开始前手先放松，绷着反而敲不快。',
        'balloon': '气球别抢，把前一个音符敲完再转过去。',
        'odd_run': '全程交互时，奇数连后要换手起。先找好下一个音。',
        'five': '五连容易抢拍的话，试试按三加二来数。',
        'where_ok': '想涨分，先看「可」落在哪一段，再谈速度。',
        'gauge': '要是难段都在后半首，前面可以留点力气。',
        'branch': '谱面分歧看的是前面那段的表现，那几小节值得多听。',
        'scroll': '到了先确认滚动速度，别让音符催着你走。',
        'half_minute': '手上有点紧的话，两首之间不妨多歇一会儿。',
        'third_time': '同一首敲到第三遍还不顺，就换一首，回头再来。',
        'drums_first': '机厅吵的时候，先抓住歌里的鼓组，旋律会慢慢浮出来。',
        'last': '最后一首留给喜欢的歌，回家路上好哼。',
        'result_screen': '敲出喜欢的成绩，结算画面可以多看两秒。',
        'empty_list': '没有非练不可的歌。空着手去，到了再挑也行。',
        'one_goal': '选好一首，还能再挑一小段，只留意那儿的换手。',
        'look_ahead': '红蓝交替密的地方，眼睛往前放半小节。',
        'rim_reach': '咔总是漏的话，看看站位，也许只是离鼓边远了点。',
        'record_self': '拿不准哪里慢了，录一段自己的鼓声听听，很诚实的。',
    }),
    *lines('before_session', {
        'ok_to_good': '离{line}差 {gap} 分。要是有总抢拍的地方，先听听那段？',
        'listen_gap': '还差 {gap} 分。出发前把拿不准的那段听熟一点。',
    }, 'gap', 'line'),
    *lines('before_session', {
        'first_slot': '《{title}》是个选择。要从别的歌开始也行。',
        'hear_title': '去机厅之前，想先听听《{title}》吗？',
    }, 'title'),
    *staged('before_session', {
        3: {'cold_wrist': '搭档的建议，手腕没热开，先别碰难谱。',
            'no_rush': '挑哪张谱都行。打完记得更新成绩，我来看看变化。'},
        4: {'pretend': '你负责敲。你说「再来一首」的时候，我负责装没听见。'},
        5: {'skip_mine': '我推的那首要是不对胃口，跳过就好，我不记仇。'},
        6: {'second_song': '难的那张放第二首。第一首别跟自己较劲。'},
        7: {'said_all': '出门前的话我都说过啦。玩得开心。'},
        8: {'only_one': '只想敲一首，就留给最想练的那首。'},
        9: {'go': '去吧。回来给我看看记录，或者什么都不看。'},
        10: {'usual': '先挑首歌？这次我听你的。'},
    }),

    # A verified new play without a verified breakthrough beside it.
    *lines('practice', {
        'heard': '这首里，哪一小节最想再敲一遍？',
        'breath': '接下来，想不想听首慢一点的歌？',
    }, 'play', issue='r20'),
    *lines('practice', {
        'into_hands': '要是再放一遍，你会从头听，还是直接找副歌？',
        'practised': '在曲名边上，我记下了「练过」。',
        'ears': '有些歌要敲过，才听得出那些细碎的伴奏。',
        'counts': '这次练习记下啦。有没有刷新纪录都一样。',
        'shelved': '把这首记进练习里了。下次要找它就方便了。',
        'which_part': '哪一段最想重来？下次可以只盯那一段。',
        'switch_hands': '换手的地方要是别扭，下回放慢听一次再敲。',
        'can_hum': '敲完还能哼出那段咚咔的话，已经赚到了。',
        'cluster': '要是记得「可」多的地方，下回可以从那段听起。',
        'rest_hands': '练过一轮了。手歇着，耳朵还可以继续听。',
        'other_beat': '还想敲的话，要不要换首节奏不一样的？',
        'map': '有的谱第一遍只够认路，再敲才开始好玩。',
        'closer': '我很好奇，这张谱读起来和听起来，哪边更难？',
        'plain': '收到，记好了。',
        'half_song': '副歌要是敲得痛快，下次可以就为它再来一遍。',
    }, 'play'),
    *staged('practice', {
        2: {'read_fresh': '每次新记录，我都从曲名开始认真读。'},
        3: {'filed': '搭档，这张也记好啦。',
            'you_know': '练得顺不顺，只有你知道。我能记下的是这次成绩。'},
        4: {'not_surprised': '记好啦。你要是想再来一次，我一点也不意外。'},
        5: {'look_closer': '个人最佳只留一个数字，练过的歌我也想记着。'},
        6: {'our_way': '翻开练习记录时，我会先看曲名，再看数字。'},
        7: {'no_occasion': '不用等大成绩才叫我。这样的记录我也爱收。'},
        8: {'same_drawer': '普通的一次练习，也和皇冠放在同一个抽屉里。'},
        9: {'drum_said': '这里多了张谱。我记得了。'},
        10: {'beside': '收好了。下一次的，也放在它旁边。'},
    }, 'play'),

    # An observed play with no recommendation attached. Neither an extra reward nor a PB is implied.
    *lines('practice', {
        'own_choice': '自己选的歌，也在练习记录里。下次想接着敲吗？',
        'no_ticket': '练过啦。选曲不用先问我，想练什么都可以。',
        'next': '这张谱我记好了。下回是再来一遍，还是换首歌？',
        'familiar': '你挑歌，我记成绩。哪怕只练这一张也行。',
    }, 'play', 'self_chosen', issue='r23'),
    *lines('practice', {
        'yours': '《{title}》我记下了。下次还想敲这首吗？',
        'line': '《{title}》呀。是哪一段让你选中了它？',
    }, 'play', 'self_chosen', 'title', issue='r23'),
    *staged('practice', {
        3: {'pencil': '搭档，这张你来挑的谱，我也写进练习册了。'},
        5: {'taste': '自己挑的这首，是想练哪段，还是就想听这首歌？'},
        8: {'favourite': '新添的这张，愿意再敲就留着。只敲这回也很好。'},
        10: {'noted': '你选的，我记着。'},
    }, 'play', 'self_chosen', issue='r23'),

    # A new play is on record and the goal is still open.
    *lines('not_yet', {
        'reserved': '这次记下了，离{line}还差 {gap} 分。这张谱给你留着。',
        'no_deadline': '{line}还没亮，差 {gap} 分。不急着补上。',
        'cluster': '差 {gap} 分。下回想先听听哪段？',
        'air': '差 {gap} 分。接着磨可以，换首歌透口气也可以。',
        'one_part': '离{line}还差 {gap} 分。要不要换个小目标练练？',
        'where_it_was': '目标还在原地，{gap} 分，什么时候接都行。',
        'honest': '先记下现在的分差，{gap} 分。哪天想看了再翻。',
        'listen_twice': '剩下的 {gap} 分先放一放也行。换首爱听的？',
        'tired': '剩 {gap} 分。手要是酸了，就别跟它耗了。',
    }, 'play', 'gap', 'line'),
    *lines('not_yet', {
        'both': '记下这次练习了。那项目标还留着，随时能接着试。',
        'open': '这项目标还开着，没有截止日期。',
        'other_song': '目标先放这儿。去敲首别的，回来也许就顺了。',
    }, 'play', 'target'),
    *staged('not_yet', {
        3: {'split': '搭档，还有 {gap} 分。下次要不要拆开练？'},
        5: {'sleep': '还差 {gap} 分。手感不对时，我会先去敲别的。'},
        6: {'keeps': '还差 {gap} 分。目标放得住，我们也放得住。'},
        8: {'stubborn': '还差 {gap} 分。想换就换，想留就留。'},
        10: {'fine': '还有 {gap} 分。嗯，不急。'},
    }, 'play', 'gap', 'line'),

    *lines('near', {
        'tap': '离{line}还有 {gap} 分。下次想再试试这张吗？',
        'close': '还差 {gap} 分就到{line}啦。下次想接着试吗？',
        'small': '{line}就在前面，还差 {gap} 分。先找准节奏吧。',
    }, 'gap', 'line', issue='r20'),
    *lines('near', {
        'few_notes': '还差 {gap} 分。越到最后，涨一点也不容易。',
        'visible': '{gap} 分。{line}已经看得见了。',
        'finish': '想收个尾的话，下面这张离{line}只有 {gap} 分。',
        'roll': '差 {gap} 分。谱里有连打的话，也可以看看那一段。',
        'as_usual': '越近越容易急。{gap} 分，照平时那样敲就行。',
        'itch': '差 {gap} 分的歌，放着也不坏，想起来手会痒。',
        'dont_rush': '开头别抢，{line}在后头呢，还差 {gap} 分。',
        'handle': '这张离{line}近，差 {gap} 分。喜欢的话再挑它吧。',
        'deep_breath': '还差 {gap} 分。热完手再敲，还是先听听歌？',
        'one_bar': '差 {gap} 分。我只知道分差，哪一段好改，还得听你的。',
    }, 'gap', 'line'),
    *staged('near', {
        3: {'knock': '搭档，差 {gap} 分的这首，放在热身之后怎么样？'},
        4: {'hush': '{gap} 分。我先不说话，免得你分心。'},
        5: {'counting': '偷偷说，这 {gap} 分我也在数。'},
        7: {'you_know': '只剩 {gap} 分。怎么敲，你比我清楚。'},
        9: {'open_it': '{gap} 分。我把它标出来，挑不挑都成。'},
    }, 'gap', 'line'),

    # The same frozen goal at two verified points. `before` is the earlier gap.
    *lines('attempts', {
        'now_only': '之前还差 {before} 分，现在只差 {gap} 分。下次还想继续吗？',
        'closer': '从差 {before} 分到差 {gap} 分。同一个目标，近了一截。',
        'shrinking': '{before}，然后是 {gap}。这串数字，我喜欢看它变小。',
        'whetstone': '同一张谱，分差从 {before} 磨到了 {gap}。',
        'you_moved': '目标没换地方，是你走近了。{before} 分，变成 {gap} 分。',
        'filled': '起初差 {before} 分。再看这次，剩 {gap} 分了。',
        'side_by_side': '{before} 和 {gap}，两次的分差并排放，一眼就看明白了。',
        'halfway': '还没到，但已经不是原来那个 {before} 分了。现在是 {gap}。',
    }, 'before', 'gap'),
    *lines('attempts', {
        'steps': '有记录的进展已经 {steps} 次了，还差 {gap} 分。',
        'same_way': '能数出的进步有 {steps} 次了。现在还差 {gap} 分。',
    }, 'steps', 'gap'),
    *staged('attempts', {
        3: {'evidence': '搭档，这两个分差我想留着。从 {before} 到 {gap}。'},
        5: {'unsure': '说实话，差 {before} 分那会儿我也没底。现在只剩 {gap} 分。'},
        6: {'remember': '还记得差 {before} 分的时候吗？这张谱现在只差 {gap} 分了。'},
        8: {'kept': '从 {before} 到 {gap}，前后两张记录我都留着。'},
        10: {'yours': '{before}。{gap}。剩下的你来写。'},
    }, 'before', 'gap'),

    # Only choices the player made and counts with evidence. Never a guess about taste or effort.
    *lines('habit', {
        'count': '我数了数，这周有 {charts} 张不同的谱留下记录。',
        'own_touch': '这周记下了 {charts} 张谱。哪一张最想再听？',
        'go_back': '这周练过的 {charts} 张谱里，有想接着练的吗？',
        'mixed_plate': '翻这周的记录，数到第 {charts} 张谱才放下笔。',
        'pick': '这周练过 {charts} 张谱。想继续哪一首，可以先放进清单。',
    }, 'charts', minimum=3),
    *lines('habit', {
        'split': '你把练习方向放在{direction}上。难段先拆短，再连起来。',
        'may_change': '方向定的是{direction}。腻了随时改，我不劝。',
        'eye': '你选了{direction}，我看谱时就先往那边看。',
    }, 'direction', minimum=3),
    *lines('habit', {
        'recent_weeks': '最近四周，有 {weeks} 周练过{practised}专项。',
        'insert': '我翻了四周的记录，有 {weeks} 周能看到{practised}专项。',
    }, 'practised', 'weeks', minimum=3),
    *lines('habit', {
        'old_friend': '《{title}》至少在 {weeks} 周里都有记录，算老朋友了。',
        'meet_again': '翻记录时常碰见《{title}》，至少 {weeks} 周都有它。',
        'neighbour': '《{title}》有至少 {weeks} 周的练习记录。想接着练吗？',
    }, 'title', 'weeks', minimum=3),

    *lines('full', {
        'stars': '这周的基础奖励拿齐了。下次想敲什么，就挑什么吧。',
        'enough': '本周的基础奖励拿满了。再敲喜欢的歌，我也会记。',
    }, 'full', issue='r20'),
    *lines('full', {
        'free': '这周的基础名额用完啦。新的个人最佳还会留下。',
        'other_account': '基础名额满了，练习我照常记。今天就到这儿也好。',
    }, 'full'),
    *lines('trio', {
        'three': '三张不同谱面的金合格，凑成了金色三重奏！',
        'rhythm': '三枚金合格，来自三张不同的谱。咚、咚、咔！',
    }, 'trio', issue='r20'),
    *lines('trio', {
        'three_ways': '金色三重奏，齐了。还记得是哪三张谱吗？',
    }, 'trio'),
    *staged('trio', {5: {'antenna': '第三枚金合格落定，我耳机上的天线都竖直了。'}}, 'trio'),
    *lines('levels', {'scale': '从轻松到挑战，三档都齐了。好丰富的一周！'}, 'levels', issue='r20'),
    *lines('levels', {
        'chord': '三档齐鸣！轻松、适当、挑战，这周你都做到了。',
        'ladder': '三个档位都有达成，这周的记录读起来真丰富。',
    }, 'levels'),
    *lines('last_gold', {
        'new': '还差一张不同谱面的金合格。想看看哪首合适吗？',
        'pair': '这周已有两张谱拿到金合格。第三张，挑喜欢的就好。',
        'beat': '三重奏还空着一个位置。第三张想选哪张不同的谱？',
    }, 'two_golds', issue='r20'),
    *lines('last_gold', {
        'other_chart': '两枚金合格到手，还差的那枚得来自另一张谱。',
        'last_voice': '再有一张不同的谱拿到金合格，就有三重奏了。',
    }, 'two_golds'),
    *lines('last_level', {
        'choice': '还差「{missing}」这一档。想试试看，还是换首熟悉的歌？',
        'note': '三档里只剩「{missing}」了。按你的节奏来就好。',
    }, 'missing', issue='r20'),
    *lines('last_level', {
        'sounded': '这周已经达成两档目标，还余「{missing}」。',
        'one_sound': '想试试「{missing}」档吗？拿到就能凑齐三档。',
    }, 'missing'),
)
