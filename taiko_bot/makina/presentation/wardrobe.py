"""Wardrobe, cosmetics shop, collection goal and seasonal themes: text, buttons and pictures from one DTO."""
from dataclasses import dataclass, replace
from functools import lru_cache

from PIL import Image, ImageDraw

from . import art, companion_layout, gallery, parts
from .canvas import (BODY, CARD, GROUND, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE, SAND_INK, SAND_TEXT,
                     SAND_TINT, TEAL, TRACK, WIDTH, Canvas)
from .collection import HOME, SHOP, TITLES, paginate, picture
from .models import CompanionDisplay, MemoryDisplay, Panel, RenderedReply
from .parts import WHITE
from .theme import ThemeDisplay

PAGE_SIZE = 4
CLOSET, HALL = ('我的衣橱', 'makina 衣橱'), ('装扮商店', 'makina 商店 装扮')
SEASON, ARCHIVE, GOAL = ('本季主题', 'makina 主题'), ('档案商店', 'makina 档案商店'), ('收藏目标', 'makina 收藏目标')
PHASES = {'upcoming': '即将开始', 'current': '本季主题', 'archive': '档案主题'}
COMPLETE = '在售商品已全部集齐'
LINES = {'palette': '换个颜色，心情也换一换？', 'background': '站在这里，好看吗？', 'frame': '以后的回忆卡，就用这一圈？',
         'expression': '这个表情，适合我吗？', 'outfit': '转一圈给你看。怎么样？', 'title': '这个名字，念起来很有节奏。',
         'bundle': '整套换上，是这个感觉。'}


@dataclass(frozen=True, slots=True)
class Piece:
    number: int
    art: str
    kind: str
    category: str
    name: str
    description: str
    price: int | None
    state: str  # worn, owned, open, short, gift, upcoming
    short: int
    origin: str
    held: int = 0
    total: int = 1
    theme: int = 0

    @property
    def season_button(self):
        return ('查看主题', f'makina 主题 {self.theme}')


@dataclass(frozen=True, slots=True)
class Slot:
    name: str
    wearing: str
    owned: int
    total: int
    low: int = 0
    high: int = 0
    sample: str = ''


@dataclass(frozen=True, slots=True)
class Season:
    number: int
    name: str
    story: str
    start: str
    end: str
    phase: str
    bundle: Piece
    pieces: tuple[Piece, ...]
    full_price: int


@dataclass(frozen=True, slots=True)
class ShopStatus:
    current: bool
    remaining: str  # First shelf with unowned items. Empty once every item currently on sale is owned.

    @property
    def next_stop(self):
        return {'season': SEASON, 'archive': ARCHIVE, 'permanent': HALL, 'titles': SHOP, '': CLOSET}[self.remaining]

    @property
    def goal_link(self):
        if self.remaining == 'titles':
            return SHOP
        return GOAL if self.remaining else TITLES

    @property
    def hall_note(self):
        if not self.remaining:
            return COMPLETE + ' · 去衣橱试试搭配'
        if self.remaining == 'titles':
            return '装扮已集齐 · 星砂商店还有常驻称号'
        if self.remaining == 'archive':
            return '本季已集齐 · 还可以逛逛档案商店' if self.current else '想看往季的主题，去档案商店吧。'
        if self.current and self.remaining == 'permanent':
            return '本季已集齐 · 看看整套搭配'
        return ''


@dataclass(frozen=True, slots=True)
class WardrobeDisplay:
    mode: str
    look: ThemeDisplay
    sand: int
    status: ShopStatus
    outcome: str = ''
    page: int = 1
    stage: str = ''
    label: str = ''
    coming: str = ''
    piece: Piece | None = None
    pieces: tuple[Piece, ...] = ()
    slots: tuple[Slot, ...] = ()
    seasons: tuple[Season, ...] = ()
    goal: bool = False
    estimate: tuple[str, str] = ('', '')
    line: str = ''


def _status(piece):
    return {'worn': '使用中', 'owned': '已收藏', 'open': '可兑换', 'short': f'还差 {piece.short} 星砂', 'gift': '礼物',
            'upcoming': '即将开始'}[piece.state]


def _cost(piece):
    if piece.price is None:
        return piece.origin
    return f'{piece.price} 星砂' + (f' · 已有 {piece.held}/{piece.total} 件' if piece.total > 1 else '')


def _balance(d, piece):
    # Both the price panel and the picture's status pill already show the exact shortfall.
    if piece.state == 'short' or d.outcome in ('purchased', 'worn', 'equipped'):
        return ''
    if d.stage == 'buy' and d.outcome in ('owned', 'gift', 'upcoming'):
        return ''  # The purchase result already explains why nothing was charged.
    if piece.state in ('worn', 'owned'):
        return '这份礼物已经收下啦。' if piece.price is None else '已经在收藏里，不会再次扣星砂。'
    if piece.state == 'gift':
        return '到达等级就会收到，不在商店出售。'
    if piece.state == 'upcoming':
        return '主题还没开始，可以先试穿。开始后随时能兑换。'
    return f'兑换后还剩 {d.sand - piece.price} 星砂。'


def _notice(d):
    piece = d.piece
    if d.stage == 'buy':
        return {'purchased': f'兑换成功，已经放进衣橱。还剩 {d.sand} 星砂。', 'review': '价格或已有的收藏刚刚有变化，请重新核对一次。',
                'insufficient': '星砂不够，没有扣款。', 'owned': f'已经在收藏里，没有重复扣款。还剩 {d.sand} 星砂。',
                'upcoming': '主题还没开始，没有扣款。', 'gift': '礼物不能用星砂兑换，没有扣款。'}.get(d.outcome, '')
    if d.stage == 'wear':
        if piece.kind == 'bundle' and d.outcome == 'worn' and piece.state != 'worn':
            return '只换上了这套里已有的装扮，称号可单独更换。'
        return '已经换上了。' if d.outcome in ('worn', 'equipped') else '还没有收藏，先试穿看看吧。'
    if d.stage == 'quote':
        if d.outcome == 'confirm':
            return f'用 {piece.price} 星砂兑换「{piece.name}」？请核对后再确认。'
        return ''
    return {'taken_off': f'已卸下{"全部装扮" if d.label == "全部" else d.label}，收藏还在衣橱里。', 'bare': '这里本来就是原来的样子。',
            'goal_saved': '记下这件收藏目标了。', 'goal_cleared': '已取消收藏目标。', 'owned': '这件已经收藏了。',
            'gift': '礼物会随成长或羁绊送到，不用设为目标。', 'missing': '没找到这件收藏，目标没有改动。'}.get(d.outcome, '')


def _primary(d):
    """The one next step for a selected item."""
    piece = d.piece
    if piece.state == 'worn':
        if piece.kind == 'title':
            return ('卸下称号', 'makina 准备卸下')
        return ('全部卸下', 'makina 卸下 全部') if piece.kind == 'bundle' else (
            f'卸下{piece.category}', f'makina 卸下 {piece.category}')
    if piece.state == 'owned':
        return ('整套换上' if piece.kind == 'bundle' else '换上', f'makina 装备 {piece.number}')
    if piece.state == 'open':
        if d.stage == 'quote' and d.outcome == 'confirm':
            return ('确认兑换', f'makina 兑换 {piece.number}')
        return ('核对价格', f'makina 商品 {piece.number}')
    if piece.state == 'short' and not d.goal:
        return ('设为收藏目标', f'makina 收藏目标 {piece.number}')
    if piece.state == 'gift':
        return ('成长礼物', 'makina 成长礼物')
    if piece.state == 'upcoming':
        return piece.season_button
    return None


def _pages(d):
    command = ('衣橱 ' if d.mode == 'rail' else '商店 ') + d.label
    return paginate(d.pieces, d.page, PAGE_SIZE, command)


def _panel(piece):
    return Panel(f'{piece.category} · {_cost(piece)}', piece.name, piece.description, _status(piece),
                 piece.state in ('worn', 'owned'))


def _season_panel(season):
    held, total = season.bundle.held, season.bundle.total
    rest = '已经集齐' if held == total else f'其余 {total - held} 件共 {season.bundle.price} 星砂'
    return Panel(f'{PHASES[season.phase]} · {season.start} 至 {season.end}', season.name, f'{season.story}\n{rest}',
                 f'已收藏 {held}/{total}', held == total, (held, total))


def _links(d, *buttons):
    # When a season isn't running, the bare theme command opens the archive itself.
    return list(dict.fromkeys(b for b in buttons if b and (b != SEASON or d.status.current)))


def _closet(d):
    panels = [Panel(slot.name, slot.wearing or '原来的样子', f'已收藏 {slot.owned}/{slot.total} 件') for slot in d.slots]
    buttons = [(slot.name, f'makina 衣橱 {slot.name}') for slot in d.slots]
    buttons += [('称号', 'makina 称号'), HALL]
    if any(slot.wearing for slot in d.slots):
        buttons += [('主题与收藏', 'makina 收藏菜单'), ('全部卸下', 'makina 卸下 全部')]
    else:
        buttons += [SEASON if d.status.current else ARCHIVE, GOAL]
    subtitle = '含礼物和已开放的主题 · 选择装扮或称号\n称号「makina 称号」'
    return picture('我的衣橱', subtitle, panels, buttons + [HOME], _notice(d))


def _rail(d):
    rows, label, nav = _pages(d)
    worn = any(piece.state == 'worn' for piece in d.pieces)
    panels = [_panel(piece) for piece in rows] or [
        Panel(d.label, f'还没有收藏{d.label}', '商店里可以先试穿，成长和羁绊也会送来礼物。')]
    buttons = [(f'换上{p.name}', f'makina 装备 {p.number}') for p in rows if p.state != 'worn']
    if worn:
        buttons.append((f'卸下{d.label}', f'makina 卸下 {d.label}'))
    return picture(f'衣橱 · {d.label}', f'已收藏 {len(d.pieces)} 件 · {label}', panels,
                   buttons + nav + [(f'逛逛{d.label}', f'makina 商店 {d.label}'), CLOSET, HOME])


def _category(slot):
    if slot.owned == slot.total:
        return f'在售款已集齐 {slot.total}/{slot.total}', '', f'makina 衣橱 {slot.name}'
    return f'{slot.low}～{slot.high} 星砂', f'在售款已收藏 {slot.owned}/{slot.total}', f'makina 商店 {slot.name}'


def _hall(d):
    panels = [_season_panel(season) for season in d.seasons]
    buttons = []
    for slot in d.slots:
        label, count, action = _category(slot)
        panels.append(Panel(slot.name, label, count or '去衣橱试试搭配'))
        buttons.append((slot.name, action))
    # A season can still have titles to collect after every cosmetic category is complete.
    first = None
    if d.status.hall_note or all(s.owned == s.total for s in d.slots):
        first = d.status.next_stop if d.status.next_stop != HALL else SEASON
    note = d.status.hall_note or '先试穿，再决定'
    return picture('装扮商店', f'可用星砂 {d.sand} · {note}', panels,
                   _links(d, first, *buttons, SEASON, ARCHIVE, d.status.goal_link, CLOSET, HOME))


def _racks(d):
    rows, label, nav = _pages(d)
    return picture(f'装扮商店 · {d.label}', f'可用星砂 {d.sand} · {label}', [_panel(piece) for piece in rows],
                   [(f'试穿{p.name}', f'makina 试穿 {p.number}') for p in rows] + nav + [HALL, CLOSET, d.status.goal_link, HOME])


def _try(d):
    piece, notice = d.piece, _notice(d)
    several = len(d.pieces) > 1
    panels = [_panel(p) for p in d.pieces]
    if not several:
        body = piece.description if piece.price is None else f'{piece.description}\n{piece.origin}'
        panels[0] = replace(panels[0], body=body)
        if not (d.stage == 'buy' and d.outcome in ('purchased', 'owned')):
            panels.append(Panel('可用星砂', str(d.sand), _balance(d, piece)))
    if any(d.estimate):
        panels.append(Panel('等待时间', d.estimate[0] or '暂不估算', d.estimate[1]))
    step = None if several else _primary(d)
    buttons = [step] if step else []
    if several:
        buttons = [(p.name, f'makina 试穿 {p.number}') for p in d.pieces]
    elif d.goal and piece.state in ('open', 'short'):
        buttons.append(GOAL)
    elif piece.state == 'open':
        buttons.append(('设为收藏目标', f'makina 收藏目标 {piece.number}'))
    if not several:
        if piece.theme and step != piece.season_button:
            buttons.append(piece.season_button)
        if piece.kind not in ('bundle', 'title'):
            buttons.append((f'更多{piece.category}', f'makina 商店 {piece.category}'))
    title = {'quote': '核对兑换' if d.outcome == 'confirm' else '查看收藏',
             'buy': '兑换结果', 'wear': '换装'}.get(d.stage, '试穿')
    first = HOME if not several and piece.state == 'worn' else None
    return picture(title, '搭配预览' if several else '', panels,
                   _links(d, first, *buttons, CLOSET, HALL, HOME), notice)


def _empty_goal(d):
    if not d.status.remaining:
        return COMPLETE, '去衣橱试试新的搭配吧。'
    if d.status.remaining == 'titles':
        return '装扮已集齐', '星砂商店还有常驻称号可选。'
    return '还没有选', '试穿喜欢的收藏时，可以把它设为目标。真希奈会帮你记着还差多少。'


def _goal_body(d):
    if d.piece.state not in ('owned', 'worn'):
        return _balance(d, d.piece)
    if not d.status.remaining:
        return COMPLETE + '。可以去衣橱试试搭配。'
    return '这件已经收藏好了。' + {'season': '本季主题还有别的选择。', 'archive': '也可以翻翻往季的主题。',
                          'permanent': '还可以看看常驻装扮。', 'titles': '还可以看看常驻称号。'}[d.status.remaining]


def _goal(d):
    piece, notice = d.piece, _notice(d)
    links = _links(d, d.status.next_stop if d.status.hall_note else None, HALL, SEASON, CLOSET, HOME)
    if piece is None:
        return picture('收藏目标', f'可用星砂 {d.sand}', [Panel('收藏目标', *_empty_goal(d))], links, notice)
    have = min(d.sand, piece.price)
    done = piece.state in ('owned', 'worn')
    panels = [Panel(f'{piece.category} · {_cost(piece)}', piece.name, _goal_body(d), _status(piece), done,
                    (have, piece.price) if piece.state in ('open', 'short') else None)]
    if any(d.estimate):
        panels.append(Panel('等待时间', d.estimate[0] or '暂不估算', d.estimate[1]))
    buttons = [d.status.next_stop] if done else []
    if piece.state == 'open':
        buttons.append(('核对价格', f'makina 商品 {piece.number}'))
    if piece.number > 200:
        buttons.append(('试穿目标', f'makina 试穿 {piece.number}'))
    return picture('收藏目标', f'可用星砂 {d.sand}', panels,
                   _links(d, *buttons, ('取消目标', 'makina 取消收藏目标'), *links), notice)


def _theme(d):
    season = d.seasons[0]
    bundle = season.bundle
    panels = [_season_panel(season)] + [_panel(piece) for piece in season.pieces]
    panels.append(Panel('整套', f'原价合计 {season.full_price} 星砂', _set_line(season)))
    buttons = [(piece.name, f'makina 试穿 {piece.number}') for piece in season.pieces]
    if bundle.state in ('open', 'short'):
        buttons.append(_offer(bundle))
    elif bundle.state in ('owned', 'worn'):
        buttons.insert(0, _wear_set(bundle))
    return picture(f'主题 · {season.name}', f'第 {season.number} 季 · {PHASES[season.phase]}', panels,
                   buttons + [ARCHIVE, HALL, HOME])


def _offer(bundle):
    name = '看看整套' if bundle.state == 'short' else '兑换其余' if bundle.held else '整套兑换'
    return name, f'makina 商品 {bundle.number}'


def _wear_set(bundle):
    return CLOSET if bundle.state == 'worn' else ('整套换上', f'makina 装备 {bundle.number}')


def _set_line(season):
    bundle = season.bundle
    if bundle.held == bundle.total:
        return '这一季的收藏已经齐了。' + ('正在穿这套，去衣橱试试混搭？' if bundle.state == 'worn' else '可以整套换上。')
    line = f'其余 {bundle.total - bundle.held} 件共 {bundle.price} 星砂，已有的不会重复扣。' if bundle.held else '可以单件换，也可以一次收齐，价格一样。'
    return line + ('换季后转入档案商店，原价不变。' if season.phase != 'archive' else '已在档案商店常驻，原价不变。')


def _archive(d):
    panels = [_season_panel(season) for season in d.seasons] or [
        Panel('档案商店', '还没有换季的主题', '每季 12 周，结束后收进这里，原价常驻，随时可以补。')]
    if d.coming:
        panels.append(Panel('下一季', d.coming, '开始前也可以先试穿。'))
    buttons = [(season.name, f'makina 主题 {season.number}') for season in d.seasons]
    return picture('档案商店', '过去的主题 · 原价常驻', panels, _links(d, *buttons, SEASON, HALL, CLOSET, HOME))


_TEXT = {'closet': _closet, 'rail': _rail, 'hall': _hall, 'shelf': _racks, 'try': _try, 'goal': _goal,
         'theme': _theme, 'archive': _archive}


def render(screen):
    d = screen.feature
    if d.mode == 'missing':
        return RenderedReply('没找到这件收藏，回商店看看吧。', tuple(_links(d, HALL, SEASON, CLOSET, HOME)))
    reply = _TEXT[d.mode](d)
    text = '\n'.join(filter(None, (reply.text, reply.caption, d.line)))
    # The fitting draws the price, remaining balance and exact confirmation
    # command on its own. Keep the full sentence in the text fallback only.
    notice = '' if d.stage == 'quote' else reply.caption
    return RenderedReply(text, reply.controls, reply.card, notice, screen)


# ---- pictures -------------------------------------------------------------------------------------

def _rounded(image, radius):
    mask = Image.new('L', (image.width * 2, image.height * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * 2, 255)
    image = image.convert('RGBA')
    image.putalpha(mask.resize(image.size, Image.LANCZOS))
    return image


@lru_cache(maxsize=48)
def _thumb(kind, name, palette, w, h, look=ThemeDisplay()):
    """A small picture of one item in use. Items without a picture of their own are drawn by the caller."""
    c = Canvas(None, theme=ThemeDisplay(name if kind == 'palette' else palette, '', '',
                                        name if kind == 'expression' else look.expression,
                                        name if kind == 'outfit' else look.outfit))
    middle, person = w / 2, parts.makina()
    if kind == 'palette':
        c.rect(0, 0, w, h * .56, TEAL)
        c.circle(w * .8, h * .3, h * .24, MINT)
        if person is not None:
            c.image(w * .8 - h * .16, h * .04, h * .32, h * .52, person)
        c.rect(w * .07, h * .16, w * .4, h * .1, WHITE, h * .05)
        c.rect(w * .07, h * .32, w * .28, h * .07, '#A9D3C6', h * .035)
        c.rect(w * .06, h * .48, w * .88, h * .42, CARD, 14)
        c.rect(w * .11, h * .58, w * .3, h * .08, INK, 6)
        c.bar(w * .11, h * .74, w * .78, .62, h=h * .07)
    elif kind in ('background', 'bundle'):
        back = art.scene(name, art.tint(palette, TEAL), 400)
        # The right half of the scene, where it is brightest, ending on its ground line.
        c.ops.append(('image', 0, 0, w, h, back, (620, round(400 - 420 * h / w), 1040, 400), False))
        if person is not None:
            c.image(w * .56 - h * .28, h * .06, h * .56, h * .91, person)
    elif kind == 'frame':
        # Drawn on a card of ordinary size and reduced, so the corners keep their proportion.
        full, w, h = (w, h), 480, 480 * h / w
        c.rect(14, 12, w - 28, h - 24, CARD, 36)
        for i, share in enumerate((.34, .5, .42)):
            c.rect((w - w * share) / 2, h * (.32 + i * .15), w * share, h * .07, INK if i == 1 else RULE, 6)
        art.frame(c, (14, 12, w - 14, h - 12), name)
        return _rounded(c.raster(round(w), round(h)).resize(tuple(map(round, full)), Image.LANCZOS), 20)
    elif person is not None:
        c.rect(0, 0, w, h, MINT)
        if kind == 'expression':
            c.circle(middle, h / 2, h * .46, CARD)
            c.image(middle - h * .46, h * .04, h * .92, h * .92, person, crop=(62, 42, 132, 112), circle=True)
        else:
            c.circle(middle, h * .62, h * .56, CARD)
            c.image(middle - h * .4, h * .03, h * .8, h * .97, person, crop=(12, 14, 160, 193))
    return _rounded(c.raster(round(w), round(h)).resize((round(w), round(h)), Image.LANCZOS), 20)


def _picture(c, x, y, w, h, piece):
    if piece.kind == 'title':
        c.rect(x, y, w, h, GROUND, 20)
        if w < 300:
            c.rect(x + 12, y + h * .22, w - 24, h * .56, MINT, 16)
            c.text(x + w / 2, y + h * .22, c.wrap(piece.name, 26, 'bold', w - 36, 1)[0], 26, TEAL, 'bold', anchor='m',
                   line=round(h * .56))
        else:
            parts.plate(c, x + 16, y + h * .2, w - 32, h * .6, piece.name, 'open', 34)
        return
    name, look = piece.art, ThemeDisplay()
    if piece.kind == 'bundle':
        look = c.theme
        name = look.background
    c.image(x, y, w, h, _thumb(piece.kind, name, c.theme.palette, w, h, look))


def _state(c, right, y, piece, room=1000):
    text = _status(piece)
    if piece.state == 'short' and c.measure(text, 26) + 44 > room:
        text = '星砂不足'
    if piece.state in ('worn', 'open'):
        return c.pill(right, y, text, WHITE, TEAL, h=48, weight='bold', right=True)
    if piece.state == 'owned':
        return c.pill(right, y, text, TEAL, TRACK, h=48, right=True, icon='check')
    return c.pill(right, y, text, BODY, NEUTRAL, h=48, right=True)


def _hero(c, screen, fact, line):
    """The real home hero with this look on, not a drawing of one."""
    c.theme = screen.feature.look
    home = replace(screen, page='home', feature=None, companion=CompanionDisplay('真希奈', fact, line, None, ''))
    return companion_layout._hero(c, home), home


def _step(c, y, step):
    x, room = MARGIN + 36, INNER - 72
    c.rect(x, y, room, 84, TEAL, 20)
    c.text(x + 28, y, '下一步 · ' + step[0], 30, CARD, 'bold', line=84)
    from ..interaction import portable
    hint = step[1] if portable(step[1]) else '请核对当前选择'
    c.text(x + room - 28, y, '点下方按钮' if c.clickable else hint, 28, CARD, anchor='r', line=84)
    return y + 84


def _row(c, y, piece):
    c.rect(MARGIN, y, INNER, 148, CARD, 28)
    _picture(c, MARGIN + 20, y + 20, 220, 108, piece)
    left, right = MARGIN + 268, WIDTH - MARGIN - 28
    side = _state(c, right, y + 50, piece)
    width = right - side - 24 - left
    c.text(left, y + 28, c.wrap(piece.name, 34, 'bold', width, 1)[0], 34, INK, 'bold', line=46)
    c.text(left, y + 80, f'{piece.category} · {_cost(piece) if piece.price else piece.origin}', 26, MUTED,
           line=38)
    return y + 148


def _grid(c, y, rows, *, priced=True):
    width, height = (INNER - 28) / 2, 408 if priced else 392
    for index, piece in enumerate(rows):
        x, top = MARGIN + index % 2 * (width + 28), y + index // 2 * (height + 28)
        c.rect(x, top, width, height, CARD, 32)
        _picture(c, x + 24, top + 24, width - 48, 184, piece)
        c.text(x + 28, top + 220, c.wrap(piece.name, 34, 'bold', width - 56, 1)[0], 34, INK, 'bold', line=46)
        c.paragraph(x + 28, top + 268, piece.description, 26, BODY, width=width - 56, line=36, max_lines=2)
        base = top + height - 60
        if priced and piece.price:
            used = parts.sand(c, x + 28, base - 2, piece.price, 36)
        else:
            c.text(x + 28, base, piece.category, 26, MUTED, line=48)
            used = 140
        _state(c, x + width - 24, base, piece, width - 76 - used)
    return y + (len(rows) + 1) // 2 * (height + 28) - 28


def _samples(c, y, screen, home, kinds):
    """The other places where a look is visible, drawn by the pages that own them."""
    if 'palette' in kinds:
        y = parts.section(c, y + 28, '本周成长 · ' + str(home.week.growth) + '/100') + 14
        c.bar(MARGIN, y, INNER, home.week.growth / 100, h=12)
        y += 16
    if 'frame' in kinds:
        memories = screen.collection.memories
        row = memories[0] if memories else MemoryDisplay(
            0, '示例纪念卡', '日期写在这里', '收进新的回忆以后，就会用上这一圈边框。', '', '')
        y = gallery.memory_card(c, parts.section(c, y + 32, '回忆卡会是这样') + 20, row)
    if 'expression' in kinds:
        y = parts.bubble(c, parts.section(c, y + 32, '说话的时候') + 20, '准备好了的话，就从喜欢的那首开始吧。')
    if 'outfit' in kinds and parts.makina() is not None:
        y = parts.section(c, y + 32, '走近看看') + 20
        c.rect(MARGIN, y, INNER, 470, MINT, 36)
        c.circle(WIDTH / 2, y + 235, 214, CARD)
        c.image(WIDTH / 2 - 137, y + 14, 274, 445, parts.makina())
        y += 470
    return y


def _draw_try(c, screen):
    d, piece = screen.feature, screen.feature.piece
    several = len(d.pieces) > 1
    if d.stage == 'wear' and d.outcome in ('worn', 'equipped'):
        fact, line = f'当前搭配 · {piece.category}', d.line or _notice(d)
    elif d.outcome == 'purchased':
        fact, line = f'收进衣橱 · {piece.name}', d.line or '收好啦。现在就换上吗？'
    elif d.stage == 'quote':
        if d.outcome == 'confirm':
            fact, line = f'核对兑换 · {piece.name}', f'{piece.price} 星砂，确认兑换后才会扣。'
        else:
            fact = f'查看收藏 · {piece.name}'
            line = {'owned': '想换上看看吗？', 'worn': '你现在用的就是这一件。', 'gift': '先看看搭起来的效果吧。',
                    'upcoming': '先看看这一季的样子吧。'}.get(piece.state, '喜欢的话，可以慢慢攒。')
    elif d.stage == 'buy':
        fact, line = f'兑换结果 · {piece.name}', _notice(d) or '这次没有扣星砂。'
    elif d.stage == 'wear':
        fact, line = f'搭配预览 · {piece.name}', '这次没有换上。'
    else:
        fact, line = '试穿中 · ' + ('搭配' if several else piece.name), '这样搭在一起，怎么样？' if several else LINES[piece.kind]
    y, home = _hero(c, screen, fact, line)
    kinds = {p.kind for p in d.pieces}
    if 'bundle' in kinds:
        kinds |= {slot for slot in ('palette', 'frame', 'expression', 'outfit') if getattr(d.look, slot)}
    if several:
        for p in d.pieces:
            y = _row(c, y + 20, p)
        return _samples(c, y, screen, home, kinds) + MARGIN
    mark, top = len(c.ops), y - 24
    x, right = MARGIN + 36, WIDTH - MARGIN - 36
    inner = right - x
    y = top + 32
    c.pill(x, y, f'{piece.category}', TEAL, MINT)
    _state(c, right, y, piece)
    y += 66
    if piece.kind == 'title':
        parts.plate(c, x, y, inner, 140, piece.name, 'owned' if piece.state in ('worn', 'owned') else 'open', 52)
        y += 160
    else:
        y += c.paragraph(x, y, piece.name, 48, INK, 'heavy', inner, 64, 2) + 4
    y += c.paragraph(x, y, piece.description, 30, BODY, width=inner, line=46) + 4
    y += c.text(x, y, piece.origin + (f' · 已有 {piece.held}/{piece.total} 件' if piece.total > 1 else ''), 26, MUTED,
                line=40) + 20
    if piece.price and piece.state in ('open', 'short', 'upcoming'):
        half = (inner - 20) / 2
        for index, (label, value, fill, ink) in enumerate((
                ('还需' if piece.held else '兑换价格', piece.price, SAND_TINT, SAND_INK), ('可用星砂', d.sand, GROUND, INK))):
            left = x + index * (half + 20)
            c.rect(left, y, half, 128, fill, 24)
            c.text(left + 26, y + 16, label, 26, ink if index == 0 else MUTED, line=36)
            parts.sand(c, left + 26, y + 56, value, 42, ink)
        y += 148
    notice = _notice(d) if d.stage in ('buy', 'wear') else ''
    if notice == line or (d.stage == 'wear' and piece.state == 'worn' and d.line):
        notice = ''
    for text, size, color in ((notice, 30, TEAL), (_balance(d, piece), 28, INK),
                              (d.estimate[0], 28, SAND_TEXT), (d.estimate[1], 26, MUTED)):
        if text:
            y += c.paragraph(x, y, text, size, color, 'medium' if color == MUTED else 'bold', inner, round(size * 1.5)) + 6
    step = HOME if piece.state == 'worn' else _primary(d)
    if step:
        y = _step(c, y + 14, step)
    y += 32
    parts.card(c, mark, top, y, 30)
    return _samples(c, y, screen, home, kinds) + MARGIN


def _draw_closet(c, screen):
    d = screen.feature
    title = next((t.name for t in screen.collection.titles if t.equipped), '')
    worn = any(slot.wearing for slot in d.slots)
    y, _ = _hero(c, screen, _notice(d) if d.line else '当前搭配',
                 d.line or _notice(d) or ('今天想换哪一件？' if worn else '先试试看，不着急决定。'))
    mark, top = len(c.ops), y - 24
    x, right = MARGIN + 36, WIDTH - MARGIN - 36
    y = top + 20
    rows = [(slot.name, slot.wearing or '原来的样子', f'{slot.owned}/{slot.total} 件', bool(slot.wearing)) for slot in d.slots]
    rows.append(('称号', title or '未装备', '', bool(title)))
    for index, (name, wearing, count, active) in enumerate(rows):
        if index:
            c.rect(x, y, right - x, 2, RULE)
        c.text(x, y, name, 28, MUTED, line=92)
        c.text(x + 120, y, wearing, 34, TEAL if active else BODY, 'bold' if active else 'medium', line=92)
        c.text(right, y, count, 28, MUTED, anchor='r', line=92)
        y += 92
    y += 16
    parts.card(c, mark, top, y, 30)
    y += 28
    if c.clickable:
        return parts.footer(c, y, '选择一类装扮或称号，看看已经拥有的搭配。')
    for line in ('衣橱含礼物和已开放的主题。商店只统计在售款。', '换配色发「makina 衣橱 配色」，换称号发「makina 称号」。',
                 '试穿不扣星砂，确认兑换时才会扣除。'):
        y += c.paragraph(MARGIN, y, line, 26, TEAL, 'bold', INNER, 42)
    return y + MARGIN


def _draw_rail(c, screen):
    d = screen.feature
    rows, label, _ = _pages(d)
    y = parts.header(c, '衣橱 · ' + d.label, f'已收藏 {len(d.pieces)} 件 · {label}') + 36
    if not rows:
        return parts.note(c, y, f'还没有收藏{d.label}', '商店里可以先试穿，成长和羁绊也会送来礼物。') + MARGIN
    return parts.footer(c, _grid(c, y, rows, priced=False), '换上喜欢的装扮，随时可以换回来。')


def _draw_hall(c, screen):
    d = screen.feature
    y = parts.header(c, '装扮商店', d.status.hall_note or d.line or '先试穿，再决定', '可用星砂', str(d.sand), icon=True) + 36
    for season in d.seasons:
        y = _season(c, y, season) + 24
    names = dict(zip(('配色', '背景', '边框', '表情', '服装'), ('palette', 'background', 'frame', 'expression', 'outfit')))
    for slot in d.slots:
        c.rect(MARGIN, y, INNER, 148, CARD, 28)
        c.image(MARGIN + 20, y + 20, 220, 108, _thumb(names[slot.name], slot.sample, c.theme.palette, 220, 108))
        left, right = MARGIN + 268, WIDTH - MARGIN - 32
        c.text(left, y + 28, slot.name, 36, INK, 'bold', line=48)
        label, count, action = _category(slot)
        c.text(left, y + 82, label, 26, SAND_TEXT, 'bold', line=38)
        if count:
            c.text(right, y + 28, count, 26, MUTED, anchor='r', line=48)
        c.text(right, y + 82, '点下方分类' if c.clickable else f'发「{action}」', 26, TEAL, anchor='r', line=38)
        y += 164
    return y - 16 + MARGIN


def _season(c, y, season):
    """One theme as a wide card: its scene, dates and collection progress."""
    top, height = y, 348
    pieces = {piece.kind: piece.art for piece in season.pieces}
    look = ThemeDisplay('', '', '', pieces.get('expression', ''), pieces.get('outfit', ''))
    c.rect(MARGIN, top, INNER, height, CARD, 32)
    c.image(WIDTH - MARGIN - 380, top + 20, 360, 176,
            _thumb('bundle', pieces['background'], pieces['palette'], 360, 176, look))
    x, room = MARGIN + 36, INNER - 72 - 370
    held, total = season.bundle.held, season.bundle.total
    c.pill(x, top + 28, PHASES[season.phase], TEAL, MINT, h=44)
    c.text(x, top + 84, season.name, 46, INK, 'heavy', line=62)
    c.paragraph(x, top + 150, season.story, 26, BODY, width=room, line=38, max_lines=2)
    c.text(x, top + 240, f'{season.start} 至 {season.end}', 26, MUTED, line=38)
    rest = '已经集齐' if held == total else f'其余 {total - held} 件 {season.bundle.price} 星砂'
    c.text(WIDTH - MARGIN - 36, top + 240, f'已收藏 {held}/{total} · {rest}', 26, SAND_TEXT, 'bold', anchor='r', line=38)
    c.bar(x, top + 296, INNER - 72, held / total)
    return top + height


def _draw_shelf(c, screen):
    d = screen.feature
    rows, label, _ = _pages(d)
    y = parts.header(c, d.label, f'装扮商店 · {label}', '可用星砂', str(d.sand), icon=True) + 36
    note = '这些都在衣橱里，点下方按钮试穿。' if all(p.state in ('worn', 'owned') for p in rows) else '点下方按钮先试穿，确认后才会扣星砂。'
    return parts.footer(c, _grid(c, y, rows), note)


def _draw_goal(c, screen):
    d, piece = screen.feature, screen.feature.piece
    if piece is None:
        title, body = _empty_goal(d)
        y = parts.header(c, '收藏目标', _notice(d) or d.line, '可用星砂', str(d.sand), icon=True) + 36
        return parts.note(c, y, title, body) + MARGIN
    done, ready = piece.state in ('owned', 'worn'), piece.state == 'open'
    line = ('已经收好啦。' if done else '星砂攒够啦。要现在换吗？' if ready else '不着急，我帮你记着。')
    y, _ = _hero(c, screen, '收藏目标 · ' + piece.name, d.line or _notice(d) or line)
    mark, top = len(c.ops), y - 24
    x, right = MARGIN + 36, WIDTH - MARGIN - 36
    y = top + 32
    c.pill(x, y, f'{piece.category}', TEAL, MINT)
    _state(c, right, y, piece)
    y += 66
    if piece.kind == 'title':
        parts.plate(c, x, y, right - x, 132, piece.name, 'owned' if done else 'open', 48)
        y += 152
    else:
        y += c.paragraph(x, y, piece.name, 48, INK, 'heavy', right - x, 64, 2) + 8
    if piece.state in ('open', 'short'):
        used = parts.sand(c, x, y, min(d.sand, piece.price), 48)
        c.text(x + used + 14, y + 4, f'/ {piece.price} 星砂', 30, MUTED, line=62)
        y += 76
        c.bar(x, y, right - x, d.sand / piece.price)
        y += 40
    for text, size, color in ((_goal_body(d), 28, INK),
                              (d.estimate[0], 30, SAND_TEXT), (d.estimate[1], 26, MUTED)):
        if text:
            y += c.paragraph(x, y, text, size, color, 'medium' if color == MUTED else 'bold', right - x,
                             round(size * 1.5)) + 6
    if ready:
        y = _step(c, y + 14, ('核对价格', f'makina 商品 {piece.number}'))
    elif done:
        y = _step(c, y + 14, d.status.next_stop)
    y += 32
    parts.card(c, mark, top, y, 30)
    return y + MARGIN


def _draw_theme(c, screen):
    d, season = screen.feature, screen.feature.seasons[0]
    bundle = season.bundle
    y, _ = _hero(c, screen, f'{PHASES[season.phase]} · {season.name}', season.story)
    mark, top = len(c.ops), y - 24
    x, right = MARGIN + 36, WIDTH - MARGIN - 36
    y = top + 28
    c.text(x, y, season.name, 46, INK, 'heavy', line=60)
    c.text(right, y, f'{bundle.held} / {bundle.total}', 40, TEAL, 'heavy', anchor='r', line=60)
    y += 64
    y += c.text(x, y, f'{season.start} 至 {season.end}', 26, MUTED, line=40) + 12
    c.bar(x, y, right - x, bundle.held / bundle.total)
    y += 36
    y += c.paragraph(x, y, _set_line(season), 26, BODY, width=right - x, line=40)
    if bundle.state in ('open', 'short'):
        y = _step(c, y + 16, _offer(bundle))
    elif bundle.state in ('owned', 'worn'):
        y = _step(c, y + 16, _wear_set(bundle))
    y += 28
    parts.card(c, mark, top, y, 30)
    for piece in season.pieces:
        y = _row(c, y + 16, piece)
    return parts.footer(c, y, f'可用星砂 {d.sand} · 点下方按钮单件试穿')


def _draw_archive(c, screen):
    d = screen.feature
    y = parts.header(c, '档案商店', '过去的主题 · 原价常驻', '可用星砂', str(d.sand), icon=True) + 36
    if not d.seasons:
        y = parts.note(c, y, '还没有换季的主题', '每季 12 周，结束后收进这里，原价常驻，随时可以补。') + 24
    for season in d.seasons:
        y = _season(c, y, season) + 24
    return (parts.note(c, y, '下一季', d.coming + '。开始前也可以先试穿。') if d.coming else y - 24) + MARGIN


_DRAW = {'closet': _draw_closet, 'rail': _draw_rail, 'hall': _draw_hall, 'shelf': _draw_shelf, 'try': _draw_try,
         'goal': _draw_goal, 'theme': _draw_theme, 'archive': _draw_archive}


def draw(c, screen):
    return _DRAW[screen.feature.mode](c, screen)


LAYOUTS = dict.fromkeys(('wardrobe', 'wardrobe_shop', 'wardrobe_try', 'collection_goal', 'season_theme', 'theme_archive',
                         'product', 'purchase_result', 'wear_result', 'equip_prompt'), draw)
