"""R2.4 cosmetics. Published numbers, ids and prices never change; a new season appends a new block.

Titles keep numbers 1-200 in collection_catalog. Everything here starts at 201:
201-219 gifts, 221-269 the permanent range, 300+10*n the n-th theme (its first number is the whole set).
"""
from dataclasses import dataclass

from . import bond_catalog
from .release_calendar import SEASON, season_start

VERSION = 'wardrobe/1'
FIRST_NUMBER = 201
# kind -> player-facing category; the first five are also the equipment slots.
KINDS = {'palette': '配色', 'background': '背景', 'frame': '边框', 'expression': '表情', 'outfit': '服装',
         'title': '称号', 'bundle': '主题套装'}
SLOTS = tuple(KINDS)[:5]
CATEGORIES = {KINDS[slot]: slot for slot in SLOTS}


@dataclass(frozen=True, slots=True)
class Item:
    number: int
    id: str
    kind: str
    name: str
    description: str
    price: int | None
    theme: int = 0


@dataclass(frozen=True, slots=True)
class Theme:
    number: int
    name: str
    story: str
    start: int
    bundle: Item
    parts: tuple[Item, ...]

    @property
    def end(self):
        return self.start + SEASON


GIFTS = tuple(Item(*row, None) for row in (
    (201, 'gift_palette_mint', 'palette', '薄荷练习本', '清清亮亮的薄荷绿，像刚翻开的练习本。'),
    (202, 'gift_frame_first', 'frame', '第一页', '细细的双线，留给最早收下的那些回忆。'),
    (203, 'gift_background_stage', 'background', '小小舞台', '两束灯光，刚好照着真希奈站的地方。'),
    (204, 'gift_palette_dusk', 'palette', '黄昏收工', '练到傍晚，窗外慢慢变成的紫色。'),
    (205, 'gift_expression_wink', 'expression', '眨眨眼', '有好消息的时候，先眨一下眼睛。'),
    (206, 'gift_frame_drum', 'frame', '鼓面纪念', '四角各放一面小太鼓。'),
    (207, 'gift_background_night', 'background', '夜色归途', '从机厅出来，沿路的窗户还亮着。'),
    (208, 'gift_outfit_ribbon', 'outfit', '红色蝴蝶结', '发间和领口各系一只红色蝴蝶结。'),
    (209, 'gift_background_honor', 'background', '荣誉之夜', '金色的光从身后铺开，留给走到这里的人。'),
    (210, 'bond_background_dawn', 'background', '清晨的鼓声', '天刚亮，远处的山一层一层醒过来。'),
    (211, 'bond_frame_together', 'frame', '并肩而行', '两枚相扣的圆环，放在回忆的四角。'),
    (212, 'bond_expression_smile', 'expression', '安心的笑', '笑起来，眼睛弯成两道小桥。'),
    (213, 'bond_background_promise', 'background', '约定的星空', '两颗挨得很近的星，中间连着一条线。'),
    (214, 'bond_outfit_memorial', 'outfit', '同行纪念外套', '象牙色的外套滚着金边，胸前别一枚纪念章。')))

PERMANENT = tuple(Item(*row) for row in (
    (221, 'palette_indigo', 'palette', '靛蓝夜读', '安静的深蓝，适合睡前翻记录。', 120),
    (222, 'palette_grape', 'palette', '葡萄鼓面', '浓一点的葡萄紫，鼓面也跟着亮起来。', 160),
    (223, 'palette_tea', 'palette', '焙茶午后', '焙茶一样的暖棕色，慢慢练也很好。', 200),
    (224, 'palette_rose', 'palette', '蔷薇丝绒', '沉稳的蔷薇红，像剧场的幕布。', 260),
    (231, 'background_ripple', 'background', '鼓点涟漪', '敲一下，波纹就一圈一圈荡开。', 300),
    (232, 'background_window', 'background', '练习室窗边', '斜斜的夕阳，从窗格落到地板上。', 380),
    (233, 'background_neon', 'background', '机厅霓虹', '一排排霓虹灯管，照着今晚的机台。', 480),
    (241, 'frame_gold', 'frame', '细金线', '一道细金线，四角各点一颗小菱形。', 200),
    (242, 'frame_sticks', 'frame', '交叉鼓棒', '两支鼓棒交叉放好，等着下一首。', 280),
    (243, 'frame_score', 'frame', '五线谱', '四角跳出几枚音符，沿着谱线排开。', 340),
    (251, 'expression_focus', 'expression', '专注', '眉毛一沉，准备开打。', 300),
    (252, 'expression_sparkle', 'expression', '眼睛发亮', '看到喜欢的曲子，眼里会冒出小星星。', 360),
    (253, 'expression_proud', 'expression', '小得意', '嘴角翘起一点点，今天手感不错。', 420),
    (261, 'outfit_glasses', 'outfit', '圆框眼镜', '翻谱面的时候戴上，看得更仔细。', 800),
    (262, 'outfit_headband', 'outfit', '鼓手头带', '红白头带系紧，外套也换上红边。', 950),
    (263, 'outfit_workwear', 'outfit', '深色工作服', '耐脏的深灰外套，修鼓、练鼓都方便。', 1200)))


def _theme(number, name, story, *rows):
    first = 290 + 10 * number
    parts = tuple(Item(first + i, *row, number) for i, row in enumerate(rows, 1))
    bundle = Item(first, f'theme_{number}', 'bundle', name, story, sum(p.price for p in parts), number)
    start = season_start(number)
    return Theme(number, name, story, start, bundle, parts)


# Same Mondays as the twelve-week chapters. The release moves both if the first one has passed.
THEMES = (
    _theme(1, '冬日暖雪', '外面在下雪，屋里亮着灯，鼓声正暖。',
           ('winter_palette', 'palette', '初雪蓝', '第一场雪落下来之前，天空的颜色。', 180),
           ('winter_background', 'background', '雪夜小屋', '小屋的窗户亮着，雪慢慢盖过山坡。', 450),
           ('winter_frame', 'frame', '六角雪花', '四角落着雪花，不会化。', 260),
           ('winter_outfit', 'outfit', '暖雪围巾', '红色针织围巾，配一件浅蓝外套。', 900),
           ('winter_title_night', 'title', '雪夜鼓手', '雪落得很轻，鼓点落得很稳。', 100),
           ('winter_title_warm', 'title', '暖炉旁的节拍', '手暖和了，就再来一首。', 150)),
    _theme(2, '樱色鼓点', '花开的时候，路上的风也有节奏。',
           ('spring_palette', 'palette', '樱花粉', '花瓣落在鼓面上的颜色。', 180),
           ('spring_background', 'background', '樱吹雪', '枝头探进来，花瓣跟着风走。', 450),
           ('spring_frame', 'frame', '樱花角', '四角各开一朵樱花。', 260),
           ('spring_expression', 'expression', '花见笑颜', '眯起眼睛笑，脸颊也染上一点粉。', 400),
           ('spring_title_petal', 'title', '追花的人', '哪里花开，就去哪里敲一首。', 100),
           ('spring_title_wind', 'title', '春风鼓点', '轻快的那一段，像风吹过去。', 150)),
    _theme(3, '夏祭夜空', '灯笼亮了一路，太鼓在祭典中间。',
           ('summer_palette', 'palette', '祭典靛', '染布一样的靛蓝，衬着灯笼的光。', 180),
           ('summer_background', 'background', '灯笼与花火', '一串灯笼挂过去，远处升起花火。', 450),
           ('summer_frame', 'frame', '灯笼角', '四盏小灯笼，挂在回忆的角上。', 260),
           ('summer_outfit', 'outfit', '祭典法被', '靛蓝法被滚着红边，头带也系好了。', 900),
           ('summer_title_lantern', 'title', '灯下鼓手', '灯笼底下，鼓声传得很远。', 100),
           ('summer_title_firework', 'title', '花火余音', '花火散了，还剩最后一拍。', 150)),
    _theme(4, '枫径慢行', '叶子红了，慢慢走，慢慢练。',
           ('autumn_palette', 'palette', '枫叶棕', '晒过太阳的枫叶，带一点暖棕。', 180),
           ('autumn_background', 'background', '枫林小径', '红叶一片一片，落在去机厅的路上。', 450),
           ('autumn_frame', 'frame', '枫叶角', '四角各夹一片枫叶。', 260),
           ('autumn_expression', 'expression', '恬静', '眼睛半垂着，正在听一段慢歌。', 400),
           ('autumn_title_path', 'title', '枫径旅人', '沿着红叶，走到下一张谱面。', 100),
           ('autumn_title_harvest', 'title', '秋日收获', '练过的每一首，都算收获。', 150)),
    _theme(5, '星夜舞台', '灯光暗下来，星星先亮了。',
           ('star_palette', 'palette', '星夜紫', '开演之前，天幕上的深紫。', 180),
           ('star_background', 'background', '银河舞台', '银河斜斜铺过舞台上方。', 450),
           ('star_frame', 'frame', '星光角', '四角各亮着一颗星。', 260),
           ('star_outfit', 'outfit', '星夜演出服', '深紫外套绣着金边，发间别一颗星。', 900),
           ('star_title_stage', 'title', '星下演奏', '抬头是星星，低头是鼓面。', 100),
           ('star_title_encore', 'title', '再来一曲', '还没听够的话，就再来一曲。', 150)))

THEME = {theme.number: theme for theme in THEMES}
ITEMS = (*GIFTS, *PERMANENT, *(part for theme in THEMES for part in theme.parts))
BUNDLES = tuple(theme.bundle for theme in THEMES)
BY_NUMBER = {item.number: item for item in (*ITEMS, *BUNDLES)}
BY_ID = {item.id: item for item in ITEMS}
TITLES = tuple(item for item in ITEMS if item.kind == 'title')


def parts(product):
    """What one purchase delivers. A set is only its own pieces at their own prices."""
    return THEME[product.theme].parts if getattr(product, 'kind', '') == 'bundle' else (product,)


def wearable(product):
    """The two titles in a set share one slot. Each must be selected separately."""
    return tuple(part for part in parts(product) if part is product or part.kind != 'title')


def started(product, now):
    number = getattr(product, 'theme', 0)
    return not number or THEME[number].start <= now


def current(now):
    return next((theme for theme in THEMES if theme.start <= now < theme.end), None)


def origin(item):
    if item.theme:
        return f'主题「{THEME[item.theme].name}」'
    if item.price is None:
        gift = next(g for g in bond_catalog.GIFTS if g.item == item.id)
        return bond_catalog.requirement(gift.track, gift.level) + '礼物'
    return '常驻商店'
