"""Weekly bond rules by week, the ten stages, and what each level or stage gives.

Kept in code, like goal_catalog, so the immutable v1 rule snapshots stay as they
are. A table applies to the weeks from its own Monday on. ensure_week copies it
into the week's frozen rules, and only that copy is ever paid from: a week that
already exists keeps the rules it was created with. Never edit a published
table, add another.
"""
from dataclasses import dataclass
from datetime import datetime
import json

from .release_calendar import STARTS
from .reward_weeks import SHANGHAI

TABLES = (
    dict(version='makina.weekly-bond/1.0.0', starts=STARTS,
         # One point at each number of different charts, and one for either of the last two.
         charts=(1, 3, 6), directions=3, cap=4,
         thresholds=(0, 3, 8, 16, 28, 44, 64, 88, 115, 145)),
)


def scheduled(tables):
    """(first week, table), oldest first. Tests and the isolated world pass their own earlier Monday."""
    rows = []
    for item in tables:
        day = datetime.fromisoformat(item['starts']).replace(tzinfo=SHANGHAI)
        if day.weekday() or day.hour or day.minute:
            raise ValueError('羁绊规则须从上海时间周一零时开始')
        rows.append((int(day.timestamp()), item))
    return tuple(sorted(rows, key=lambda row: row[0]))


SCHEDULE = scheduled(TABLES)


def table(week):
    return next((found for start, found in reversed(SCHEDULE) if start <= week), None)


def frozen(rules, week):
    """What a new week stores. Weeks before the first table keep exactly the old snapshot."""
    found = table(week)
    return dict(rules, weekly_bond=found) if found else rules


def current(raw, rules):
    """The thresholds follow the player's newest week, so points and stages change over together."""
    rule = json.loads(raw).get('weekly_bond') if raw else None
    return dict(rules, bond_thresholds=rule['thresholds']) if rule else rules


LATEST_RULES = 'SELECT rules FROM cycle WHERE player=? ORDER BY week DESC LIMIT 1'


def effective(conn, player, rules):
    row = conn.execute(LATEST_RULES, (player,)).fetchone()
    return current(row[0] if row else None, rules)


@dataclass(frozen=True, slots=True)
class Stage:
    level: int
    name: str
    line: str


STAGES = tuple(Stage(i, *row) for i, row in enumerate((
    ('初次见面', '我是真希奈。先挑一首你喜欢的，我们慢慢认识吧。'),
    ('渐渐熟悉', '一起记下的练习多起来了。下一首想听你来选。'),
    ('练习伙伴', '现在可以正式叫你练习伙伴啦。想让我怎么称呼你？'),
    ('默契萌芽', '你起拍，我就跟着数。这样的配合我很喜欢。'),
    ('值得信赖', '想挑战也好，想练熟悉的歌也好，我都陪你看看。'),
    ('心有灵犀', '翻到以前练过的曲子，我也会想起那几拍。'),
    ('一路同行', '这本练习册已经好厚了。我们接着往后写吧。'),
    ('重要的伙伴', '能一起记下这么多首歌，我真的很开心。'),
    ('不变的约定', '想敲鼓的时候就来，这个约定一直有效。'),
    ('长久的陪伴', '从第一拍到现在，谢谢你和我一起走了这么远。'),
), 1))
STAGE = {stage.level: stage for stage in STAGES}
NICKNAME_LEVEL = 3


@dataclass(frozen=True, slots=True)
class Gift:
    track: str
    level: int
    item: str
    kind: str
    name: str

    @property
    def source(self):
        return f'{self.track}/{self.level}'


# Item ids and names belong to wardrobe_catalog; a test keeps the two lists equal. A gift is free and permanent.
GIFTS = tuple(Gift(*row) for row in (
    ('level', 3, 'gift_palette_mint', '配色', '薄荷练习本'),
    ('level', 5, 'gift_frame_first', '边框', '第一页'),
    ('level', 8, 'gift_background_stage', '背景', '小小舞台'),
    ('level', 12, 'gift_palette_dusk', '配色', '黄昏收工'),
    ('level', 15, 'gift_expression_wink', '表情', '眨眨眼'),
    ('level', 18, 'gift_frame_drum', '边框', '鼓面纪念'),
    ('level', 20, 'gift_background_night', '背景', '夜色归途'),
    ('level', 25, 'gift_outfit_ribbon', '服装', '红色蝴蝶结'),
    ('level', 30, 'gift_background_honor', '背景', '荣誉之夜'),
    ('bond', 4, 'bond_background_dawn', '背景', '清晨的鼓声'),
    ('bond', 5, 'bond_frame_together', '边框', '并肩而行'),
    ('bond', 7, 'bond_expression_smile', '表情', '安心的笑'),
    ('bond', 9, 'bond_background_promise', '背景', '约定的星空'),
    ('bond', 10, 'bond_outfit_memorial', '服装', '同行纪念外套'),
))


@dataclass(frozen=True, slots=True)
class Page:
    """A numbered story. The number is what players type and never changes."""
    number: int
    track: str
    level: int

    @property
    def id(self):
        return f'{self.track}/{self.level}'


PAGES = tuple(Page(i, track, level) for i, (track, level) in enumerate(
    [('bond', n) for n in range(1, 11)] + [('level', n) for n in (2, 10, 15, 20, 25, 30)], 1))


def reached(track, level, profile):
    return profile['bond_level' if track == 'bond' else 'level'] >= level


def requirement(track, level):
    return f'羁绊 {level} 级' if track == 'bond' else f'成长 {level} 级'
