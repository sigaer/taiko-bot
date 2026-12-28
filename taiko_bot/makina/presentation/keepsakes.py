"""Personal memories as keepsakes: a page of the album, one framed card, and the same card ready to share."""
from dataclasses import dataclass
from importlib import import_module

from . import collection, parts
from .canvas import (BODY, CARD, CORAL, CORAL_INK, CORAL_TINT, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE,
                     SAND, SAND_INK, SAND_TEXT, SAND_TINT, TEAL, WIDTH)
from .models import AnonymousPage, Card, Panel, RenderedReply


@dataclass(frozen=True, slots=True)
class KeepsakeCard:
    kind: str
    tag: str
    title: str
    song: str
    chart: str
    date: str
    start: str
    change: str
    result: str
    notes: tuple[str, ...] = ()
    quote: str = ''
    frame: str = ''


@dataclass(frozen=True, slots=True)
class MemoryItem:
    number: int
    title: str
    tag: str
    song: str
    chart: str
    date: str
    line: str
    favorite: bool
    kind: str


@dataclass(frozen=True, slots=True)
class MemoryList:
    rows: tuple[MemoryItem, ...]
    filter: str
    page: int
    pages: int
    counts: tuple[tuple[str, int], ...]
    today: tuple[tuple[str, MemoryItem], ...] = ()
    pending: bool = False
    notice: str = ''


@dataclass(frozen=True, slots=True)
class MemoryDetail:
    number: int
    card: KeepsakeCard | None
    favorite: bool
    newer: int | None = None
    older: int | None = None
    notice: str = ''


@dataclass(frozen=True, slots=True)
class ShareScreen:
    confirmed: bool
    outcome: str
    card: object | None
    back: str
    draw: object | None = None
    panels: tuple[Panel, ...] = ()


LIST = ('个人回忆', 'makina 个人回忆')
ALBUM = ('固定纪念册', 'makina 回忆')
EXPERIENCES = ('共同经历', 'makina 共同经历')
EMPTY = {'全部': ('第一张，等下一次练习', '练喜欢的歌也可以。练完更新成绩，值得留念的时刻会收在这里。'),
         '收藏': ('还没有放进收藏的回忆', '打开一张回忆卡，按提示收藏后就会出现在这里。')}
NOTE = '以前的成绩在「makina 履历」，每一次小进步在「makina 共同经历」。'
HIDDEN = '卡片只有上面这些内容。昵称、账号和其他记录都不会出现。'
SHARE_COPY = {'share_none': '这次没有等待确认的预览。请在原会话操作，或从回忆卡、回信、季度、周年重新预览。',
              'share_expired': '这次预览超过 10 分钟，已经失效。想分享的话，再预览一次就好。',
              'share_changed': '预览或卡片内容有了变化，先重新预览一次吧。',
              'share_missing': '没找到可以分享的内容，回去挑一张吧。',
              'share_cancelled': '好，这次不分享。已发出的预览和卡片仍会留在聊天里。'}
# accent, tint, ink on the tint
_LOOK = {'crown': (SAND, SAND_TINT, SAND_INK), 'near': (CORAL, CORAL_TINT, CORAL_INK), 'plain': (TEAL, MINT, TEAL)}
_TONE = dict(perfect='crown', combo='crown', gold='crown', clear='crown', first='near', reunion='near', day='near',
             long='near')


def look(kind):
    return _LOOK[_TONE.get(kind, 'plain')]


def _join(*values):
    return '\n'.join(filter(None, values))


def _song(row):
    return ' · '.join(filter(None, (row.song, row.chart)))


def _panels(card):
    panels = [Panel(card.date, card.title, _song(card))]
    panels += [Panel(label, '', body) for label, body in (('起点', card.start), ('变化', card.change),
                                                         ('这一刻', card.result), ('备注', '\n'.join(card.notes))) if body]
    if card.quote:
        panels.append(Panel('真希奈说', '', card.quote))
    return panels


def _ordinals(info):
    positions = {}
    for row in (*(row for _, row in info.today), *info.rows):
        positions.setdefault(row.number, len(positions) + 1)
    return positions


def _list(screen, info):
    positions = _ordinals(info)
    counts = dict(info.counts)
    panels = [Panel(f'{label} · 第{positions[row.number]}张', row.title, _join(_song(row), row.line)) for label, row in info.today]
    panels += [Panel(f'第{positions[row.number]}张 · {row.date}' + (' · 已收藏' if row.favorite else ''), row.title,
                     _join(_song(row), row.line)) for row in info.rows]
    if not info.rows:
        panels.append(Panel('', *EMPTY.get(info.filter, (f'「{info.filter}」里还没有回忆', '换个分类看看吧。'))))
    if info.pending:
        panels.append(Panel('', '更早的共同记录还在整理', '选择「继续整理」可以接着看，其他记录也会慢慢补上。'))
    panels.append(Panel('', '', _join('分类 · ' + '　'.join(f'{name} {count}' for name, count in info.counts), NOTE)))
    suffix = '' if info.filter == '全部' else ' ' + info.filter
    seen, links = set(), []
    for row in (*(row for _, row in info.today), *info.rows):
        if row.number not in seen and len(links) < 4:
            seen.add(row.number)
            links.append((f'翻开第{positions[row.number]}张回忆', f'makina 回忆卡 {row.number}'))
    if info.page > 1:
        links.append(('上一页', f'makina 个人回忆{suffix} {info.page - 1}'))
    if info.page < info.pages:
        links.append(('下一页', f'makina 个人回忆{suffix} {info.page + 1}'))
    names = list(counts)
    order = names[names.index(info.filter) + 1:] + names[:names.index(info.filter)]
    links += [(f'看{name}', 'makina 个人回忆' + ('' if name == '全部' else ' ' + name)) for name in order if counts[name]][:1]
    if info.pending:
        links.append(('继续整理', 'makina 整理回忆'))
    if not info.rows and info.filter == '全部':
        links.extend((('自主练习', 'makina 自主练习'), ('查看推荐', '推荐歌曲')))
    links += [ALBUM, EXPERIENCES, collection.HOME]
    title = '个人回忆' + ('' if info.filter == '全部' else ' · ' + info.filter)
    subtitle = f"共 {counts[info.filter]} 张 · 第 {info.page}/{info.pages} 页"
    if len(links) > 10:
        # The fixed album is also in the home album menu. Keep page and return controls.
        links.remove(ALBUM)
    return Card(title, subtitle, tuple(panels)), links


def _detail(info):
    n = info.number
    links = [('移出收藏', f'makina 取消收藏 {n}') if info.favorite else ('收藏', f'makina 收藏回忆 {n}'),
             ('分享预览', f'makina 分享 回忆 {n}')]
    if info.newer:
        links.append(('更近的一张', f'makina 回忆卡 {info.newer}'))
    if info.older:
        links.append(('更早的一张', f'makina 回忆卡 {info.older}'))
    subtitle = info.card.tag + (' · 已收藏' if info.favorite else '')
    return Card('个人回忆', subtitle, tuple(_panels(info.card))), [*links, LIST, collection.HOME]


def render(screen):
    info = screen.feature
    extra = _join(screen.collection.announcement, screen.legacy.announcement)
    if isinstance(info, ShareScreen):
        return _share(screen, info)
    if isinstance(info, MemoryDetail) and info.card is None:
        return RenderedReply(_join('没找到这张回忆，回列表看看吧。', extra), (LIST, collection.HOME))
    card, links = _list(screen, info) if isinstance(info, MemoryList) else _detail(info)
    caption = _join(info.notice, extra)
    text = _join(caption, card.transcript())
    return RenderedReply(text, tuple(links), card, caption, screen)


def share_notice(outcome, back):
    return RenderedReply(SHARE_COPY.get(outcome, SHARE_COPY['share_missing']), (('返回', back), collection.HOME))


def _share(screen, info):
    if info.outcome != 'share_ready':
        return share_notice(info.outcome, info.back)
    back = ('返回', info.back)
    screen = AnonymousPage(screen.page, info)
    panels = tuple(info.panels or _panels(info.card))
    if info.confirmed:
        # The shared reply is only the card: no notices, balances or name.
        card = Card('真希奈的纪念卡', '', panels)
        return RenderedReply(card.transcript(), (('打开真希奈', 'makina'),), card, '', screen)
    card = Card('分享预览', '还没有分享。', (*panels, Panel('', '', HIDDEN)))
    caption = '预览在当前聊天里可见。10 分钟内可确认或取消，确认后只在这里分享。'
    return RenderedReply(_join(card.transcript(), caption),
                         (('确认分享', 'makina 确认分享'), ('取消分享', 'makina 取消分享'), back), card, caption, screen)


# Drawing.

def _heart(c, x, y, size, color=CORAL):
    s = size / 20
    c.circle(x - 4.6 * s, y - 3 * s, 5.4 * s, color)
    c.circle(x + 4.6 * s, y - 3 * s, 5.4 * s, color)
    c.ops.append(('polygon', ((x - 9.4 * s, y - .4 * s), (x + 9.4 * s, y - .4 * s), (x, y + 10 * s)), color))


def _drum(c, x, y, r, color, face=CARD):
    """A small taiko seen from the front."""
    c.circle(x, y, r, color)
    c.circle(x, y, r * .74, face)
    c.circle(x, y, r * .2, color)


def _frame(c, item, kind, x, y, w, h):
    """The equipped frame draws itself; otherwise a thin double line with drum corners."""
    try:
        draw = getattr(import_module('.wardrobe', __package__), 'draw_frame', None)
    except ModuleNotFoundError:
        draw = None
    if item and draw and draw(c, item, x, y, w, h):
        return
    accent, tint, _ = look(kind)
    c.rect(x, y, w, h, CARD, 40, accent, 5)
    c.rect(x + 16, y + 16, w - 32, h - 32, None, 28, tint, 3)
    for cx, cy in ((x + 34, y + 34), (x + w - 34, y + 34), (x + 34, y + h - 34), (x + w - 34, y + h - 34)):
        c.circle(cx, cy, 20, CARD)
        _drum(c, cx, cy, 13, accent)


def _phrases(c, text, size, weight, width):
    """Break at punctuation when that keeps both lines whole."""
    lines = []
    for paragraph in text.splitlines():
        if c.measure(paragraph, size, weight) > width:
            cuts = [i for i, char in enumerate(paragraph[:-1], 1) if char in '，。！？、·' and
                    c.measure(paragraph[:i], size, weight) <= width and
                    c.measure(paragraph[i:].lstrip(), size, weight) <= width]
            if cuts:
                cut = min(cuts, key=lambda i: abs(2 * i - len(paragraph)))
                lines += [paragraph[:cut].rstrip(' ·'), paragraph[cut:].lstrip()]
                continue
        lines += c.wrap(paragraph, size, weight, width)
    return lines


def draw_card(c, y, card):
    """The framed keepsake; returns its bottom. Shared by the page, the preview and the shared picture."""
    accent, tint, ink = look(card.kind)
    ops, top = c.ops, y
    c.ops = []
    x, inner = MARGIN + 64, INNER - 128
    right = x + inner
    y += 60
    c.pill(x, y, card.tag, ink, tint, h=52, pad=24, weight='bold')
    c.text(right, y, card.date if c.measure(card.date, 28, 'bold') < inner - 220 else '', 28, MUTED, 'bold', 'r', line=52)
    y += 72
    if c.measure(card.date, 28, 'bold') >= inner - 220:
        y += c.text(x, y, card.date, 28, MUTED, 'bold', line=44) + 4
    for line in c.wrap(card.title, 58, 'heavy', inner, 2):
        y += c.text(x, y, line, 58, INK, 'heavy', line=78)
    if card.song:
        y += 14
        mark = y
        for line in c.wrap(card.song, 38, 'bold', inner - 56, 2):
            y += c.text(x + 56, y, line, 38, TEAL, 'bold', line=52)
        _drum(c, x + 20, mark + 26, 20, accent)
        if card.chart:
            y += c.text(x + 56, y, card.chart, 28, MUTED, line=40)
    y += 28
    c.rect(x, y, inner, 2, RULE)
    y += 32
    nodes = []
    for label, body in (('起点', card.start), ('变化', card.change), ('这一刻', card.result)):
        if not body:
            continue
        last = label == '这一刻'
        nodes.append((y + 18, last))
        y += c.text(x + 56, y, label, 26, MUTED, line=36) + 2
        size, weight = (38, 'heavy') if last else (32, 'bold')
        for line in _phrases(c, body, size, weight, inner - 56):
            y += c.text(x + 56, y, line, size, INK if last else BODY, weight, line=round(size * 1.42))
        y += 24
    if len(nodes) > 1:
        c.ops.insert(0, ('rect', x + 18, nodes[0][0], x + 22, nodes[-1][0], 0, tint, None, 0))
    for center, last in nodes:
        if last:
            c.sparkle(x + 20, center, 40, accent)
        else:
            c.circle(x + 20, center, 11, CARD, accent, 5)
    for line in card.notes:
        y += c.paragraph(x, y, line, 26, MUTED, width=inner, line=38) + 8
    if card.quote:
        y += 8
        lines = _phrases(c, card.quote, 30, 'medium', inner - 216)
        height = max(116, len(lines) * 44 + 48)
        c.rect(x, y, inner, height, tint, 28)
        c.circle(x + 72, y + height / 2, 48, CARD)
        if parts.makina() is not None:
            c.image(x + 24, y + height / 2 - 48, 96, 96, parts.makina(), crop=(44, 6, 156, 118), circle=True)
        for i, line in enumerate(lines):
            c.text(x + 148, y + (height - len(lines) * 44) / 2 + i * 44, line, 30, INK, line=44)
        y += height
    y += 60
    body, c.ops = c.ops, ops
    _frame(c, card.frame, card.kind, MARGIN, top, INNER, y - top)
    c.ops += body
    return y


def _row(c, y, row, position, label=''):
    accent, tint, ink = look(row.kind)
    mark, top = len(c.ops), y
    x, right = MARGIN + 44, WIDTH - MARGIN - 32
    y += 26
    side = c.measure(f'第{position}张', 26) + (44 if row.favorite else 0)
    c.text(right, y, f'第{position}张', 26, MUTED, anchor='r', line=40)
    if row.favorite:
        _heart(c, right - side + 16, y + 20, 24)
    used = c.pill(x, y, label or row.tag, ink, tint, h=40, pad=16, weight='bold')
    date = c.wrap(row.date, 26, 'medium', right - side - 20 - x - used - 16, 1)[0]
    c.text(x + used + 16, y, date, 26, MUTED, line=40)
    y += 50
    y += c.paragraph(x, y, row.title, 38, INK, 'heavy', right - x, 54)
    if row.song:
        tail = ' · ' + row.chart if row.chart else ''
        y += c.paragraph(x, y, row.song + tail, 28, TEAL, 'bold', right - x, 42)
    if row.line:
        y += c.paragraph(x, y, row.line, 28, BODY, width=right - x, line=42)
    y += 24
    parts.card(c, mark, top, y)
    c.rect(MARGIN, top + 28, 10, y - top - 56, accent, 5)
    return y


def _tabs(c, y, info):
    x = MARGIN
    for name, count in info.counts:
        text = f'{name} {count}'
        width = c.measure(text, 26, 'bold') + 36
        if x + width > WIDTH - MARGIN:
            x, y = MARGIN, y + 60
        fg, bg = (CARD, TEAL) if name == info.filter else (TEAL, MINT) if count else (MUTED, NEUTRAL)
        x += c.pill(x, y, text, fg, bg, h=48, pad=18, weight='bold') + 10
    return y + 48


def memories(c, screen):
    info = screen.feature
    y = parts.header(c, '个人回忆', '我们一起练习以后，值得留下的时刻', '已收下', str(dict(info.counts)['全部']), '张') + 24
    y = _tabs(c, y, info) + 28
    positions = _ordinals(info)
    for label, row in info.today:
        y = _row(c, y, row, positions[row.number], label) + 18
    for row in info.rows:
        y = _row(c, y, row, positions[row.number]) + 18
    if not info.rows:
        y = parts.note(c, y, *EMPTY.get(info.filter, (f'「{info.filter}」里还没有回忆', '换个分类看看吧。'))) + 18
    if info.pending:
        y = parts.note(c, y, '更早的共同记录还在整理', '选择「继续整理」可以接着看，其他记录也会慢慢补上。') + 18
    if info.rows or info.today:
        prompt = f'第 {info.page}/{info.pages} 页 · ' + ('点下方按钮翻开一张' if c.clickable else '翻开回忆，看看那天的记录')
    elif info.filter == '全部':
        prompt = '去「自主练习」看看最近的记录' if c.clickable else '发「makina 自主练习」看看最近的记录'
    else:
        prompt = '选择其他分类，看看更多回忆' if c.clickable else '发「makina 个人回忆」返回全部分类'
    c.text(WIDTH / 2, y + 10, prompt, 28, BODY, 'bold', 'm', 40)
    if not c.clickable and dict(info.counts).get('皇冠') and info.filter != '皇冠':
        c.text(WIDTH / 2, y + 54, '「makina 个人回忆 皇冠」可以只看一类', 26, MUTED, anchor='m', line=38)
        y += 38
    c.text(WIDTH / 2, y + 54, NOTE, 26, MUTED, anchor='m', line=38)
    return y + 92 + MARGIN


def memory(c, screen):
    info = screen.feature
    y = parts.crumb(c, '个人回忆' + ('　　' if info.favorite else ''))
    if info.favorite:
        _heart(c, WIDTH - MARGIN - 18, MARGIN + 19, 30)
    return draw_card(c, y + 8, info.card) + MARGIN


def _shared(c, y, info):
    return info.draw(c, y, info.card) if info.draw else draw_card(c, y, info.card)


def preview(c, screen):
    # Not parts.crumb: that line carries the player's name.
    c.text(MARGIN, MARGIN, '分享预览', 44, INK, 'heavy', line=60)
    c.pill(WIDTH - MARGIN, MARGIN + 6, '还没有分享', SAND_TEXT, SAND_TINT, right=True, weight='bold')
    y = _shared(c, MARGIN + 84, screen.feature)
    c.text(WIDTH / 2, y + 28, HIDDEN, 26, MUTED, anchor='m', line=38)
    return y + 66 + MARGIN


def shared(c, screen):
    c.spaced(MARGIN, MARGIN, parts.EYEBROW, 26, TEAL)
    c.text(WIDTH - MARGIN, MARGIN, '和真希奈的一页', 26, MUTED, anchor='r')
    return _shared(c, MARGIN + 56, screen.feature) + MARGIN


LAYOUTS = {'personal_memories': memories, 'memory_card': memory, 'share_preview': preview, 'share_card': shared}
