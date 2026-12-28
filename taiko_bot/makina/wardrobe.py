"""R2.4 cosmetics, collection goals and seasonal themes. Prices and pieces live in wardrobe_catalog."""
from datetime import datetime
from math import ceil
import re

from . import collection, voice
from . import wardrobe_catalog as shelf
from .collection_catalog import TITLES
from .features import Hint
from .presentation import wardrobe as view
from .presentation.theme import ThemeDisplay
from .qq import Command
from .reward_weeks import SHANGHAI, WEEK, week_start

# The trade pages also serve titles (numbers below 201); attach returns None there and the title pages answer.
PRODUCT_PAGES = {'商品': 'product', '兑换': 'purchase_result', '确认兑换': 'purchase_result', '装备': 'wear_result',
                 '试戴': 'equip_prompt'}
PAGES = {'衣橱': 'wardrobe', '卸下': 'wardrobe', '装扮商店': 'wardrobe_shop', '试穿': 'wardrobe_try',
         '收藏目标': 'collection_goal', '取消收藏目标': 'collection_goal', '主题': 'season_theme',
         '档案商店': 'theme_archive', **PRODUCT_PAGES}
LAYOUTS, render = view.LAYOUTS, view.render
_KINDS = '|'.join(shelf.CATEGORIES)
_NUMBER = r'#?([1-9][0-9]{0,5})'
_PAGE = r'(?:\s+(?:第)?([1-9][0-9]{0,3})页?)?'
RECENT_WEEKS = 4


def parse(tail):
    from . import public_preview
    if preview := public_preview.parse(tail):
        return preview
    match = re.fullmatch(rf'衣橱(?:\s+({_KINDS}))?{_PAGE}', tail)
    if match:
        return Command('衣橱', page=int(match[2] or 1), preference=match[1])
    match = re.fullmatch(rf'商店\s+({_KINDS}|装扮|主题|称号){_PAGE}', tail)
    if match:
        page = int(match[2] or 1)
        if match[1] == '称号':
            return Command('商店', page=page)
        if match[1] == '主题':
            return Command('主题')
        return Command('装扮商店', page=page, preference=None if match[1] == '装扮' else match[1])
    match = re.fullmatch(rf'试穿((?:\s+#?[1-9][0-9]{{0,5}}){{1,5}})', tail)
    if match:
        numbers = re.findall(r'\d+', match[1])
        return Command('试穿', number=int(numbers[0]), preference=' '.join(numbers))
    match = re.fullmatch(rf'卸下\s+({_KINDS}|全部|称号)', tail)
    if match:
        return Command('卸下称号', 'unequip') if match[1] == '称号' else Command('卸下', 'r2.takeoff', preference=match[1])
    match = re.fullmatch(rf'收藏目标(?:\s+{_NUMBER})?', tail)
    if match:
        return Command('收藏目标', 'r2.goal', int(match[1])) if match[1] else Command('收藏目标')
    if tail == '取消收藏目标':
        return Command(tail, 'r2.goal_clear')
    match = re.fullmatch(rf'主题(?:\s+{_NUMBER})?', tail)
    if match:
        return Command('主题', number=int(match[1]) if match[1] else None)
    match = re.fullmatch(rf'档案商店{_PAGE}', tail)
    if match:
        return Command('档案商店', page=int(match[1] or 1))
    return Command('装扮商店') if tail in ('装扮', '装扮商店') else None


def equipped(conn, player):
    """The player's current look. An unknown or missing item falls back to the original drawing."""
    rows = conn.execute('SELECT slot,item_id FROM equipped_item WHERE player=?', (player,))
    return ThemeDisplay(**{slot: item for slot, item in rows
                           if item in shelf.BY_ID and shelf.BY_ID[item].kind == slot and slot in shelf.SLOTS})


def _goal(conn, player):
    row = conn.execute("SELECT value FROM makina_setting WHERE player=? AND name='collection_goal'", (player,)).fetchone()
    return collection.find(int(row[0])) if row and row[0].isdecimal() else None


def act(conn, grant, command, now, *, receipt=None):
    player = grant.player_id
    if command.verb == 'r2.takeoff':
        if command.preference == '全部':
            gone = conn.execute('DELETE FROM equipped_item WHERE player=?', (player,))
        else:
            gone = conn.execute('DELETE FROM equipped_item WHERE player=? AND slot=?',
                                (player, shelf.CATEGORIES[command.preference]))
        return 'taken_off' if gone.rowcount else 'bare'
    if command.verb == 'r2.goal_clear':
        conn.execute("DELETE FROM makina_setting WHERE player=? AND name='collection_goal'", (player,))
        return 'goal_cleared'
    if command.verb != 'r2.goal':
        raise ValueError('未知装扮操作')
    product = collection.find(command.number)
    if product is None:
        return 'missing'
    if product.price is None:
        return 'gift' if product.number >= shelf.FIRST_NUMBER else 'missing'
    if all(collection.owned(conn, player, part) for part in shelf.parts(product)):
        return 'owned'
    conn.execute("INSERT INTO makina_setting VALUES(?,?,?,?) ON CONFLICT(player,name) DO UPDATE SET "
                 'value=excluded.value,updated_at=excluded.updated_at',
                 (player, 'collection_goal', str(product.number), now))
    return 'goal_saved'


def recent_income(conn, player, now):
    """(star sand, complete weeks) over at most the last four full weeks, or None without two weeks of income."""
    week = week_start(now)
    joined = conn.execute('SELECT created_at FROM player WHERE player=?', (player,)).fetchone()
    if not joined:
        return None
    since = max(week - RECENT_WEEKS * WEEK, week_start(joined[0]))
    rows = [row[0] for row in conn.execute(
        'SELECT SUM(sand) FROM reward WHERE player=? AND week>=? AND week<? GROUP BY week', (player, since, week))]
    weeks = (week - since) // WEEK
    return (sum(rows), weeks) if weeks >= 2 and sum(value > 0 for value in rows) >= 2 else None


def _shop_status(inventory, now):
    """Look only at the pieces on sale today, including titles and permanently available past seasons."""
    current = shelf.current(now)
    if current and collection.missing(current.bundle, inventory):
        remaining = 'season'
    elif any(t.end <= now and collection.missing(t.bundle, inventory) for t in shelf.THEMES):
        remaining = 'archive'
    elif any(item.id not in inventory for item in shelf.PERMANENT):
        remaining = 'permanent'
    elif any(t.price and t.id not in inventory for t in TITLES):
        remaining = 'titles'
    else:
        remaining = ''
    return view.ShopStatus(current is not None, remaining)


def attach(conn, grant, state, command, now):
    if not command.public_preview and command.page_name in PRODUCT_PAGES and (command.number or 0) < shelf.FIRST_NUMBER:
        return None
    player = grant.player_id
    page = command.page_name
    goal = _goal(conn, player) if page in (*PRODUCT_PAGES, '试穿', '收藏目标', '取消收藏目标') else None
    product = collection.find(command.number) if page in (*PRODUCT_PAGES, '试穿') else goal
    status = _shop_status(state['inventory'], now)
    facts = dict(now=now, worn=state['theme'], goal=goal, command=command, status=status)
    rack = _Shelf(facts, state)
    piece = rack.piece(product) if product and (product.price is not None or product.number >= shelf.FIRST_NUMBER) else None
    income = recent_income(conn, player, now) if piece and piece.state == 'short' else None
    line = _reaction(conn, player, state, now, command, product, piece, income, status)
    return dict(facts, income=income, line=line)


def _reaction(conn, player, state, now, command, product, piece, income, status):
    """Only a successful trade or a verified current wish may sound like one."""
    outcome = state.get('collection_outcome')
    page = command.page_name
    if page == '装扮商店' and not command.preference:
        if status.hall_note:
            return ''
        return voice.page_line(conn, player, state, now, 'shop_browse')
    if outcome == 'purchased' and piece:
        partial = piece.kind == 'bundle' and any(
            state['inventory'].get(part.id, now) < now for part in shelf.parts(product))
        return voice.page_line(conn, player, state, now, 'shop_bought', item=piece.name, partial_set=partial)
    if outcome in ('worn', 'equipped') and piece and piece.state == 'worn':
        return voice.page_line(conn, player, state, now, 'equipped', item=piece.name, **{piece.kind: True})
    if outcome == 'taken_off':
        return voice.page_line(conn, player, state, now, 'equipped', removed=True)
    if page != '收藏目标' or outcome and outcome != 'goal_saved':
        return ''
    if not piece:
        if status.remaining in ('', 'titles'):
            return ''
        return voice.page_line(conn, player, state, now, 'collection_goal', unset=True)
    if piece.state in ('short', 'open'):
        weeks = _weeks(piece.short, income)
        return voice.page_line(conn, player, state, now, 'collection_goal', item=piece.name, ready=piece.state == 'open',
                               gap=piece.short, weeks=weeks if weeks and weeks <= 52 else None)
    return ''


def hints(conn, grant, state, now):
    goal = _goal(conn, grant.player_id)
    if goal is None or not shelf.started(goal, now):
        return
    left = collection.missing(goal, state['inventory'])
    price, sand = sum(part.price for part in left), state['available_sand']
    if left and sand >= price:
        yield Hint(55, f'收藏目标「{goal.name}」的星砂攒够了。', '去看看', f'makina 商品 {goal.number}')
    elif left:
        yield Hint(20, f'收藏目标「{goal.name}」· {sand}/{price} 星砂', '收藏目标', 'makina 收藏目标')


def subject(command, state):
    product = collection.find(command.number) if command.number else None
    if not product or state.get('collection_outcome') not in ('equipped', 'worn'):
        return ''
    if getattr(product, 'kind', '') == 'bundle':
        parts = state.get('worn_parts')
        return 'wear/' + '/'.join(parts) if parts else ''
    return product.id


# ---- facts to display DTO -------------------------------------------------------------------------

def _day(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y-%m-%d')


def _weeks(short, income):
    return ceil(short * income[1] / income[0]) if income and income[0] > 0 else None


def _estimate(short, income):
    need = _weeks(short, income)
    if need is None:
        return '', '最近的星砂收入还不足两周，先不估算时间。'
    total, weeks = income
    basis = f'按最近 {weeks} 个完整周共得 {total} 星砂估算，练得多少会让它变化。'
    return (f'大约还要 {need} 周' if need <= 52 else '大约要一年以上'), basis


def _look(worn, products):
    look = {slot: getattr(worn, slot) for slot in shelf.SLOTS}
    for product in products:
        for part in shelf.parts(product):
            if getattr(part, 'kind', 'title') in look:
                look[part.kind] = part.id
    return ThemeDisplay(**look)


class _Shelf:
    """Shared context for turning catalog rows into cards."""

    def __init__(self, facts, data):
        self.now, self.worn = facts['now'], facts['worn']
        self.inventory, self.sand, self.title = data['inventory'], data['available_sand'], data.get('equipped')

    def wearing(self, item):
        return item.id == (self.title if item.kind == 'title' else getattr(self.worn, item.kind, None))

    def piece(self, item):
        if item is None:
            return None
        kind = getattr(item, 'kind', 'title')
        if item.number < shelf.FIRST_NUMBER:
            state = ('worn' if self.title == item.id else 'owned' if item.id in self.inventory
                     else 'open' if self.sand >= item.price else 'short')
            return view.Piece(item.number, item.id, kind, shelf.KINDS[kind], item.name, item.description, item.price,
                              state, max(0, item.price - self.sand), '星砂商店')
        left = collection.missing(item, self.inventory)
        price = sum(part.price or 0 for part in left) if item.price else None
        parts = shelf.parts(item)
        if not left:
            state = 'worn' if all(self.wearing(part) for part in shelf.wearable(item)) else 'owned'
        elif item.price is None:
            state = 'gift'
        elif not shelf.started(item, self.now):
            state = 'upcoming'
        else:
            state = 'open' if self.sand >= price else 'short'
        return view.Piece(item.number, item.id, kind, shelf.KINDS[kind], item.name, item.description,
                          price if left else item.price, state, max(0, (price or 0) - self.sand), shelf.origin(item),
                          len(parts) - len(left), len(parts), item.theme)

    def season(self, theme):
        phase = ('upcoming' if self.now < theme.start else 'current' if self.now < theme.end else 'archive')
        return view.Season(theme.number, theme.name, theme.story, _day(theme.start), _day(theme.end - 1), phase,
                           self.piece(theme.bundle), tuple(map(self.piece, theme.parts)), theme.bundle.price)


def project(facts, data, catalog):
    if facts is None:
        return None
    command, now, worn = facts['command'], facts['now'], facts['worn']
    rack = _Shelf(facts, data)
    outcome = data.get('collection_outcome', '')
    page = command.page_name
    fields = dict(look=worn, sand=rack.sand, outcome=outcome, page=command.page, line=facts['line'],
                  status=facts['status'])
    names = {item.id: item.name for item in shelf.ITEMS}
    if page in ('衣橱', '卸下'):
        kind = shelf.CATEGORIES.get(command.preference)
        rows = [item for item in shelf.ITEMS if item.kind == kind and item.id in rack.inventory] if page == '衣橱' else []
        rows.sort(key=lambda item: not rack.wearing(item))
        fields.update(mode='rail' if kind and page == '衣橱' else 'closet', label=command.preference or '',
                      pieces=tuple(map(rack.piece, rows)),
                      slots=tuple(view.Slot(shelf.KINDS[slot], names.get(getattr(worn, slot), ''),
                                            sum(i.kind == slot and i.id in rack.inventory for i in shelf.ITEMS),
                                            sum(i.kind == slot and (i.id in rack.inventory or shelf.started(i, now))
                                                for i in shelf.ITEMS)) for slot in shelf.SLOTS))
    elif page == '装扮商店':
        kind = shelf.CATEGORIES.get(command.preference)
        season = shelf.current(now)
        if kind:
            rows = [item for item in shelf.ITEMS if item.kind == kind and item.price and shelf.started(item, now)]
            # This season first, then what is still to collect, cheapest first.
            rows.sort(key=lambda i: (i.id in rack.inventory, not (season and i.theme == season.number), i.price, i.number))
            fields.update(mode='shelf', label=command.preference, pieces=tuple(map(rack.piece, rows)))
        else:
            slots = []
            for slot in shelf.SLOTS:
                rows = [i for i in shelf.ITEMS if i.kind == slot and i.price and shelf.started(i, now)]
                slots.append(view.Slot(shelf.KINDS[slot], '', sum(i.id in rack.inventory for i in rows), len(rows),
                                       min(i.price for i in rows), max(i.price for i in rows), rows[0].id))
            fields.update(mode='hall', slots=tuple(slots), seasons=(rack.season(season),) if season else ())
    elif page == '主题':
        theme = shelf.THEME.get(command.number) if command.number else shelf.current(now)
        if not command.number and not theme:
            # Before opening day, the normal entrance can already preview the next collection.
            theme = next((t for t in shelf.THEMES if t.start > now), None)
        if theme:
            fields.update(mode='theme', seasons=(rack.season(theme),), look=_look(worn, (theme.bundle,)))
        else:
            fields.update(mode='missing' if command.number else 'archive', seasons=_archive(rack, now), label='主题')
    elif page == '档案商店':
        fields.update(mode='archive', seasons=_archive(rack, now), label='档案商店',
                      coming=next((f'{t.name} · {_day(t.start)} 开始' for t in shelf.THEMES if t.start > now), ''))
    elif page in ('收藏目标', '取消收藏目标'):
        product = facts['goal']
        piece = rack.piece(product)
        estimate = _estimate(piece.short, facts['income']) if piece and piece.state == 'short' else ('', '')
        fields.update(mode='goal', piece=piece, estimate=estimate,
                      look=_look(worn, (product,)) if piece and piece.number >= shelf.FIRST_NUMBER else worn)
    else:
        numbers = [int(n) for n in command.preference.split()] if page == '试穿' else [command.number]
        products = [collection.find(n) for n in numbers]
        if None in products or not command.public_preview and any(p.number < shelf.FIRST_NUMBER for p in products):
            fields.update(mode='missing')
        else:
            piece = rack.piece(products[0])
            fields.update(mode='try', stage={'试穿': 'try', '试戴': 'try', '商品': 'quote', '装备': 'wear'}.get(page, 'buy'),
                          piece=piece, pieces=tuple(map(rack.piece, products)), look=_look(worn, products),
                          goal=bool(facts['goal'] and facts['goal'].number == piece.number),
                          estimate=_estimate(piece.short, facts['income']) if piece.state == 'short' else ('', ''))
            if fields['stage'] == 'wear' and outcome in ('worn', 'equipped'):
                fields['look'] = worn
    return view.WardrobeDisplay(**fields)


def _archive(rack, now):
    return tuple(rack.season(theme) for theme in reversed(shelf.THEMES) if theme.end <= now)
