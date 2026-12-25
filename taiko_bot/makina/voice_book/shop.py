"""Shop and wardrobe. Never hurries a purchase and never links it to closeness."""
from .line import lines, staged

LINES = (
    *lines('shop_browse', {
        'try_free': '随便看。试穿不收星砂。',
        'your_sand': '星砂是你敲出来的，想花想存都对。',
        'mirror': '有几件挂出来之前，我自己先照过镜子。',
        'archive': '过了季的会搬去档案商店，不用赶。',
        'first_sight': '挑东西和挑歌一样，第一眼喜欢的多半没错。',
        'useless': '别问实用不实用。除了鼓棒，这儿都不实用。',
        'just_look': '只看不买也欢迎，橱窗就是给人看的。',
    }),
    *staged('shop_browse', {
        3: {'green': '搭档，要问我意见的话，我会偏心绿色。'},
        5: {'not_me': '有一件我觉得不太衬我。哪件先不说，怕影响生意。'},
        7: {'sit': '逛累了就坐，橱窗又不会跑。'},
        9: {'enough': '其实现在这样也挺好。当然，换换也好。'},
    }),
    *lines('shop_bought', {
        'counted': '成交！星砂我数过了，一粒不多收。',
        'good_eye': '好眼光。',
    }),
    *lines('shop_bought', {
        'wrapped': '「{item}」归你啦，我帮你包好了。',
        'any_time': '「{item}」是你的了，什么时候换上都行。',
    }, 'item'),
    *lines('shop_bought', {'difference': '已经有的没再收，只算了还差的那几件。'}, 'partial_set'),
    *staged('shop_bought', {
        4: {'guessed': '我早猜你会挑它。好吧，是刚刚才猜的。'},
        6: {'here': '架子上少一件，我们这儿多一件。'},
        9: {'keep': '收好啦。东西会旧一点，歌不会。'},
    }),
    *lines('equipped', {
        'used_to': '换好了。第一眼有点不习惯，第二眼就喜欢上了。',
        'yours': '现在这一页，一看就是你的。',
    }),
    *lines('equipped', {'fits': '「{item}」换上了，整页都精神了。'}, 'item'),
    *lines('equipped', {'turn': '新衣服换好了。转个身给你看？',
                        'pockets': '先检查口袋。嗯，扳手放得下。'}, 'outfit'),
    *lines('equipped', {'where_stand': '新背景挂好了。我站哪儿比较不挡？'}, 'background'),
    *lines('equipped', {'frame': '给回忆换了新相框，旧歌也显得郑重了。'}, 'frame'),
    *lines('equipped', {'rehearsed': '这个新表情我练过，对着鼓面练的。'}, 'expression'),
    *lines('equipped', {'paint': '颜色换好了，像把房间重新刷了一遍。'}, 'palette'),
    *lines('equipped', {'put_away': '收起来了，想换回来的时候还在衣橱里。',
                        'original': '好，换回原来的样子。这样也清爽。'}, 'removed'),
    *staged('equipped', {
        5: {'honest': '你挑的？说真的，比我自己配得好。'},
        8: {'remember': '以后翻到现在这几页，看颜色就知道是什么时候。'},
    }),
    *lines('collection_goal', {
        'none': '还没有收藏目标。逛到心动的再定。',
    }, 'unset'),
    *lines('collection_goal', {
        'set': '收藏目标定为「{item}」。它又不会走，慢慢来。',
        'look': '「{item}」还在架子上，去看两眼不收星砂。',
    }, 'item'),
    *lines('collection_goal', {
        'gap': '离「{item}」还差 {gap} 星砂，照常敲歌就会靠近。',
        'counting': '还差 {gap} 星砂。我替你数着，不替你急。',
    }, 'item', 'gap'),
    *lines('collection_goal', {'estimate': '照最近的收入估算，大约还要 {weeks} 周。算个参考。'}, 'item', 'gap', 'weeks'),
    *lines('collection_goal', {
        'ready': '星砂够了。「{item}」要不要带走，你说了算。',
        'wait_too': '够换「{item}」了。想再捂两天也行。',
    }, 'item', 'ready'),
    *staged('collection_goal', {4: {'peek': '路过橱窗，我替你瞄了一眼「{item}」，还在。'}}, 'item'),
)
