"""Bond stage, stories, preferred name and gifts. One frozen DTO feeds both the transcript and the picture."""
from dataclasses import dataclass
from math import cos, pi, sin
import re

from . import copy, parts
from .canvas import (BODY, CARD, CORAL, CORAL_INK, CORAL_TINT, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE,
                     SAND_INK, SAND_TINT, TEAL, TRACK, WIDTH)
from .models import Card, Panel, RenderedReply

HOME = ('返回主页', 'makina')
BOND = ('我们的羁绊', 'makina 羁绊')
STORIES = ('翻开故事', 'makina 故事')
GIFTS = ('成长礼物', 'makina 成长礼物')
NAME = ('设置称呼', 'makina 称呼')
WARDROBE = ('去衣橱', 'makina 衣橱')
RESET = ('恢复默认', 'makina 称呼 默认')

NAME_RESULTS = {
    'name_saved': '记住啦，以后就这么叫你。',
    'name_reset': '好，恢复成默认的「你」。',
    'name_locked': '称呼要到羁绊 3 级才能设置。这次没有保存。',
    'name_length': '这个称呼太长了，请控制在 12 个字以内。这次没有保存。',
    'name_invalid': '这个称呼暂时用不了。请用汉字、假名、字母或数字，不要带链接、表情和特殊符号。这次没有保存。',
}

X, RIGHT, ROOM = MARGIN + 36, WIDTH - MARGIN - 36, INNER - 72
_PINK = '#F6D5CB'


@dataclass(frozen=True, slots=True)
class Tick:
    label: str
    progress: str
    done: bool


@dataclass(frozen=True, slots=True)
class WeekBond:
    value: int
    cap: int
    ticks: tuple[Tick, ...]
    directions: tuple[str, ...]
    note: str
    advice: str
    help: str
    settles: str
    pending: str


@dataclass(frozen=True, slots=True)
class Step:
    level: int
    name: str
    points: int
    reached: bool


@dataclass(frozen=True, slots=True)
class BondPage:
    level: int
    name: str
    line: str
    points: int
    progress: int
    needed: int | None
    next_name: str
    changes: tuple[str, ...]
    path: tuple[Step, ...]
    week: WeekBond
    story: int | None
    can_name: bool
    adjusted: str


@dataclass(frozen=True, slots=True)
class StoryRow:
    number: int
    title: str
    need: str
    track: str
    open: bool
    read: bool


@dataclass(frozen=True, slots=True)
class StoryList:
    rows: tuple[StoryRow, ...]


@dataclass(frozen=True, slots=True)
class StoryPage:
    number: int
    title: str
    paragraphs: tuple[str, ...]
    need: str
    now: str
    previous: int | None = None
    following: int | None = None


@dataclass(frozen=True, slots=True)
class NamePage:
    name: str
    unlocked: bool
    result: str
    level: int
    limit: int
    line: str = ''


@dataclass(frozen=True, slots=True)
class GiftRow:
    track: str
    level: int
    kind: str
    name: str
    need: str
    acquired: str
    story: int | None = None


@dataclass(frozen=True, slots=True)
class GiftPage:
    rows: tuple[GiftRow, ...]
    level: int
    bond: int


# --- shared wording: each sentence is written once and used by text and picture ---

def _distance(info, *, clickable=False):
    if info.needed is None:
        story = f'\n这段故事已开放「makina 故事 {info.story}」。' if info.story and not clickable else ''
        return '已到最后一个阶段，练习照常记录。' + story
    return f'再攒 {info.needed - info.progress} 点，就到「{info.next_name}」'


def _week_title(week):
    return f'本周已攒 {week.value}/{week.cap} 点'


def _directions(week):
    if week.directions:
        return '已有方向 · ' + '、'.join(week.directions)
    return '这周还没有核实到练习。' if not week.value else '这周的练习已记下。'


def _settles(week):
    return f'这周的点数在 {week.settles}起更新时记入。'


def _story_state(row):
    if not row.open:
        return row.need + '后翻开'
    return '已读' if row.read else '可以翻开'


GROUPS = (('bond', '羁绊故事'), ('level', '成长篇章'))
GIFT_GROUPS = (('level', '成长等级礼物'), ('bond', '羁绊礼物'))
GIFT_NOTE = '含故事和装扮，到达等级后永久保留'
NAME_RULE = '用汉字、假名、字母或数字，最多 {} 个字。称呼会显示在你的页面和图片里。'


def _name_state(info):
    if info.name:
        return f'现在叫你「{info.name}」'
    return '现在叫你「你」' if info.unlocked else f'羁绊 3 级后可以设置，现在是 {info.level} 级'


def _name_reply(info):
    if info.line:
        return ('记住啦。' if info.result == 'name_saved' else '恢复成默认称呼了。') + info.line
    return NAME_RESULTS.get(info.result, '')


def _story_empty(info):
    if info.need:
        return '这一篇还没到翻开的时候', f'{info.need}后就能翻开。{info.now}，慢慢来就好。'
    return '没有找到这一篇', '回故事目录里挑一篇吧。'


# --- transcript and buttons ---

def _join(*lines):
    return '\n'.join(filter(None, lines))


def _bond_card(info):
    week = info.week
    panels = [Panel(f'羁绊 {info.level} 级', info.name, _join(info.line, f'累计 {info.points} 点', _distance(info), info.adjusted)),
              Panel('本周羁绊', _week_title(week), _join(
                  *(f"{'✓' if t.done else '○'} {t.label}  {t.progress}" for t in week.ticks), week.note,
                  _directions(week),
                  week.advice, week.help, _settles(week), week.pending))]
    if info.changes:
        panels.append(Panel('下一阶段', info.next_name, '\n'.join(info.changes)))
    panels.append(Panel('十个阶段', '', '\n'.join(f"{s.level} · {s.name} · {s.points} 点" for s in info.path)))
    controls = [('翻开这一段故事', f'makina 故事 {info.story}') if info.story else None, STORIES, GIFTS,
                NAME if info.can_name else None, ('本周成长', 'makina 周计划'), HOME]
    return Card('我们的羁绊', '', tuple(panels)), controls


def _stories_card(info):
    panels = [Panel(label, '', '\n'.join(f'{r.number} · {r.title} · {_story_state(r)}' for r in info.rows if r.track == track))
              for track, label in GROUPS]
    unread = [r for r in info.rows if r.open and not r.read][:4]
    controls = [(f'{r.number} · {r.title}', f'makina 故事 {r.number}') for r in unread]
    return (Card('故事', f'可以翻开 {sum(r.open for r in info.rows)}/{len(info.rows)} 篇 · 选择已解锁的故事阅读', tuple(panels)),
            [*controls, BOND, GIFTS, HOME])


def _story_card(info):
    if not info.paragraphs:
        title, body = _story_empty(info)
        return Card(title, '', (Panel('', '', body),)), [STORIES, BOND, HOME]
    controls = [('上一篇', f'makina 故事 {info.previous}') if info.previous else None,
                ('下一篇', f'makina 故事 {info.following}') if info.following else None, ('故事目录', 'makina 故事'), BOND, HOME]
    return Card(info.title, f'第 {info.number} 篇 · {info.need}', (Panel('', '', '\n'.join(info.paragraphs)),)), controls


def _name_card(info):
    body = _join(_name_reply(info), NAME_RULE.format(info.limit),
                 '发送「makina 称呼 名字」设置称呼。')
    # A game nickname must never become an executable command on someone else's keyboard.
    controls = [RESET if info.name else None, BOND, HOME]
    return Card('怎么称呼你', '', (Panel('', _name_state(info), body),)), controls


def _gift_state(row):
    if row.story:
        return row.acquired or row.need
    return row.acquired + ' 收到' if row.acquired else row.need


def _gifts_card(info):
    panels = [Panel(label, '', '\n'.join(f'{r.kind}「{r.name}」 · {_gift_state(r)}' for r in info.rows if r.track == track))
              for track, label in GIFT_GROUPS]
    got = sum(bool(r.acquired) for r in info.rows)
    return (Card('成长礼物', f'已收到 {got}/{len(info.rows)} 份 · {GIFT_NOTE}', tuple(panels)),
            [WARDROBE if got else None, STORIES, BOND, ('成长档案', 'makina 成长'), HOME])


_CARDS = {BondPage: _bond_card, StoryList: _stories_card, StoryPage: _story_card, NamePage: _name_card, GiftPage: _gifts_card}


def render(screen):
    card, controls = _CARDS[type(screen.feature)](screen.feature)
    caption = _join(*dict.fromkeys((copy.notice_text(screen.notice) if screen.notice.completed else '',
                                    screen.collection.announcement, screen.legacy.announcement)))
    return RenderedReply(_join(card.transcript(), caption), tuple(filter(None, controls)), card, caption, screen)


# --- pictures ---

def _portrait(c, cx, cy, radius):
    c.circle(cx, cy, radius, CARD)
    if parts.makina() is not None:
        c.image(cx - radius, cy - radius, radius * 2, radius * 2, parts.makina(), crop=(44, 6, 156, 118), circle=True)


def _phrases(c, text, size, width):
    """Fill lines with whole phrases. A phrase longer than a line falls back to plain wrapping."""
    lines = ['']
    for phrase in re.findall(r'[^，。！？、…]+[，。！？、…]*', text):
        if c.measure(lines[-1] + phrase, size, 'bold') <= width:
            lines[-1] += phrase
        else:
            lines.append(phrase)
    return '\n'.join(filter(None, lines))


def _bond_hero(c, info):
    mark = len(c.ops)
    parts.eyebrow(c, 38, 640, color=CORAL_INK, rule='#E9B7A8')
    y = 92
    y += c.text(MARGIN, y, f'羁绊 {info.level} 级', 30, CORAL_INK, 'bold', line=44) + 4
    y += c.text(MARGIN, y, info.name, 64, INK, 'heavy', line=84) + 14
    y += c.paragraph(MARGIN, y, _phrases(c, info.line, 32, 580), 32, INK, 'bold', 580, 48) + 26
    c.bar(MARGIN, y, 580, 1 if info.needed is None else info.progress / info.needed, CORAL, CARD, 20)
    y += 36
    y += c.paragraph(MARGIN, y, f'累计 {info.points} 点', 28, CORAL_INK, 'bold', 580, 42)
    y += c.paragraph(MARGIN, y, _distance(info, clickable=c.clickable), 28, BODY, width=580, line=42)
    if info.adjusted:
        y += 6 + c.paragraph(MARGIN, y + 6, info.adjusted, 26, CORAL_INK, width=580, line=39)
    bottom = max(420, y + 48)
    foreground = c.ops[mark:]
    del c.ops[mark:]
    c.rect(0, 0, WIDTH, bottom, _PINK)
    c.circle(844, bottom / 2, 164, outline='#EDBBAC', width=2)
    _portrait(c, 844, bottom / 2, 122)
    # Ten small drums around her, one for each stage already shared.
    for i in range(10):
        angle = -pi / 2 + i * 2 * pi / 10
        cx, cy = 844 + 164 * cos(angle), bottom / 2 + 164 * sin(angle)
        c.circle(cx, cy, 13, CORAL if i < info.level else CARD, '#EDBBAC', 0 if i < info.level else 3)
    c.ops.extend(foreground)
    return bottom


def _bond_week(c, y, week):
    mark, top = len(c.ops), y
    y += 32
    c.text(X, y, '本周羁绊', 34, INK, 'bold', line=52)
    c.text(RIGHT, y, f'/ {week.cap} 点', 28, MUTED, anchor='r', line=56)
    c.text(RIGHT - c.measure(f'/ {week.cap} 点', 28) - 12, y, str(week.value), 48, CORAL, 'heavy', anchor='r', line=52)
    y += 72
    for tick in week.ticks:
        c.rect(X, y, ROOM, 68, CORAL_TINT if tick.done else NEUTRAL, 18)
        c.circle(X + 38, y + 34, 18, CORAL if tick.done else CARD)
        if tick.done:
            c.check(X + 38, y + 34, 24, CARD)
        c.text(X + 74, y, tick.label, 28, CORAL_INK if tick.done else BODY, 'bold' if tick.done else 'medium', line=68)
        c.text(RIGHT - 24, y, tick.progress, 28, CORAL_INK if tick.done else MUTED, 'bold', anchor='r', line=68)
        y += 80
    y += 8
    if week.note:
        y += c.paragraph(X, y, week.note, 28, CORAL_INK, 'bold', ROOM, 42) + 8
    y += c.paragraph(X, y, _directions(week), 28, BODY, width=ROOM, line=42) + 8
    if week.advice:
        y += c.paragraph(X, y, week.advice, 30, INK, 'bold', ROOM, 45) + 10
    for text in filter(None, (week.help, _settles(week), week.pending)):
        y += c.paragraph(X, y, text, 26, MUTED, width=ROOM, line=39)
    y += 32
    parts.card(c, mark, top, y, 30)
    return y


def _path(c, y, info):
    y = parts.section(c, y, '十个阶段') + 20
    width, height = (INNER - 16) / 2, 80
    for i, step in enumerate(info.path):
        # Read down the left column first, like a page of the practice book.
        x, top = MARGIN + (i // 5) * (width + 16), y + (i % 5) * (height + 12)
        here = step.level == info.level
        c.rect(x, top, width, height, CORAL if here else CORAL_TINT if step.reached else CARD, 20)
        ink = CARD if here else CORAL_INK if step.reached else MUTED
        c.text(x + 40, top, str(step.level), 30, ink, 'heavy', anchor='m', line=height)
        c.text(x + 76, top, step.name, 30, CARD if here else INK if step.reached else BODY, 'bold', line=height)
        c.text(x + width - 22, top, f'{step.points} 点', 26, ink, anchor='r', line=height)
    return y + 5 * (height + 12) - 12


def bond(c, screen):
    info = screen.feature
    y = _bond_week(c, _bond_hero(c, info) + 28, info.week)
    if info.changes:
        mark, top = len(c.ops), y + 24
        y = top + 32
        c.text(X, y, '下一阶段', 28, CORAL_INK, 'bold', line=48)
        c.text(X + 140, y, info.next_name, 36, INK, 'heavy', line=48)
        y += 64
        for change in info.changes:
            c.sparkle(X + 12, y + 22, 22)
            y += c.paragraph(X + 40, y, change, 29, BODY, width=ROOM - 40, line=44) + 6
        y += 26
        parts.card(c, mark, top, y, 30)
    return _path(c, y + 40, info) + MARGIN


def _story_list(c, screen, info):
    y = parts.header(c, '故事', '从下方选择已解锁的故事' if c.clickable else '选择已解锁的故事阅读', '可以翻开', str(sum(r.open for r in info.rows)),
                     f'/ {len(info.rows)}') + 32
    for track, label in GROUPS:
        rows = [r for r in info.rows if r.track == track]
        if not rows:
            continue
        tint, ink = (CORAL_TINT, CORAL_INK) if track == 'bond' else (MINT, TEAL)
        y = parts.section(c, y, label) + 18
        mark, top = len(c.ops), y
        y += 14
        for i, row in enumerate(rows):
            if i:
                c.rect(X, y, ROOM, 2, RULE)
            c.circle(X + 28, y + 42, 28, tint if row.open else NEUTRAL)
            c.text(X + 28, y, str(row.number), 28, ink if row.open else MUTED, 'heavy', anchor='m', line=84)
            state = _story_state(row)
            if row.open and not row.read:
                room = c.pill(RIGHT, y + 18, state, SAND_INK, SAND_TINT, right=True, weight='bold')
            else:
                c.text(RIGHT, y, state, 26, MUTED, anchor='r', line=84)
                room = c.measure(state, 26)
            title = c.wrap(row.title, 32, 'bold', ROOM - 96 - room, 1)[0]
            c.text(X + 76, y, title, 32, INK if row.open else MUTED, 'bold', line=84)
            y += 84
        y += 14
        parts.card(c, mark, top, y, 28)
        y += 36
    return y - 36 + MARGIN


def _story(c, screen, info):
    if not info.paragraphs:
        y = parts.header(c, '故事') + 32
        return parts.note(c, y, *_story_empty(info)) + MARGIN
    coral = info.need.startswith('羁绊')
    band, ink = (_PINK, CORAL_INK) if coral else (TRACK, TEAL)
    c.rect(0, 0, WIDTH, 300, band)
    parts.eyebrow(c, 38, 640, color=ink, rule=ink)
    c.text(MARGIN, 96, f'第 {info.number} 篇 · {info.need}', 28, ink, 'bold', line=42)
    size = 60
    while size > 40 and c.measure(info.title, size, 'heavy') > 660:
        size -= 2
    c.paragraph(MARGIN, 148, info.title, size, INK, 'heavy', 660, 80, 1)
    _portrait(c, 884, 168, 104)
    mark, top = len(c.ops), 268
    y = top + 52
    for text in info.paragraphs:
        y += c.paragraph(X + 12, y, text, 34, INK, width=ROOM - 24, line=58) + 30
    y += 18
    c.sparkle(WIDTH / 2 - 34, y, 18, CORAL if coral else TEAL)
    c.sparkle(WIDTH / 2, y, 26, CORAL if coral else TEAL)
    c.sparkle(WIDTH / 2 + 34, y, 18, CORAL if coral else TEAL)
    y += 48
    parts.card(c, mark, top, y, 32)
    return y + MARGIN


def stories(c, screen):
    info = screen.feature
    return (_story_list if isinstance(info, StoryList) else _story)(c, screen, info)


def nickname(c, screen):
    info = screen.feature
    y = parts.header(c, '怎么称呼你') + 32
    if info.result:
        y = parts.bubble(c, y, _name_reply(info)) + 28
    mark, top = len(c.ops), y
    y += 44
    y += c.paragraph(X, y, _name_state(info), 42 if info.unlocked else 34, CORAL_INK, 'heavy', ROOM, 58) + 16
    y += c.paragraph(X, y, NAME_RULE.format(info.limit), 28, BODY, width=ROOM, line=43) + 20
    for command, label in (('makina 称呼 名字', '设置'), ('makina 称呼 默认', '恢复')):
        if c.clickable and label == '恢复':
            continue
        c.rect(X, y, ROOM, 72, MINT, 18)
        c.text(X + 24, y, label, 28, MUTED, line=72)
        c.text(X + 104, y, command, 30, TEAL, 'bold', line=72)
        y += 84
    y += 24
    parts.card(c, mark, top, y, 30)
    return y + MARGIN


def gifts(c, screen):
    info = screen.feature
    got = sum(bool(r.acquired) for r in info.rows)
    y = parts.header(c, '成长礼物', GIFT_NOTE, '已收到', str(got), f'/ {len(info.rows)}') + 32
    for track, label in GIFT_GROUPS:
        tint, ink = (CORAL_TINT, CORAL_INK) if track == 'bond' else (MINT, TEAL)
        y = parts.section(c, y, label, f"现在 {info.bond if track == 'bond' else info.level} 级") + 18
        mark, top = len(c.ops), y
        y += 14
        for i, row in enumerate(r for r in info.rows if r.track == track):
            if i:
                c.rect(X, y, ROOM, 2, RULE)
            held = bool(row.acquired)
            c.rect(X, y + 16, 60, 52, tint if held else NEUTRAL, 16)
            c.text(X + 30, y + 16, str(row.level), 28, ink if held else MUTED, 'heavy', anchor='m', line=52)
            c.text(X + 84, y, row.kind, 26, MUTED, line=84)
            c.text(X + 204, y, row.name, 32, INK if held else BODY, 'bold', line=84)
            c.text(RIGHT, y, _gift_state(row), 26, ink if held else MUTED, 'bold' if held else 'medium', anchor='r', line=84)
            y += 84
        y += 14
        parts.card(c, mark, top, y, 28)
        y += 36
    return y - 36 + MARGIN


LAYOUTS = {'bond': bond, 'stories': stories, 'nickname': nickname, 'gifts': gifts}
