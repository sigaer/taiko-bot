"""Text and matching buttons share one page selection for the QQ keyboard."""
from .copy import COLLECTION_FEEDBACK
from .models import RenderedReply

HOME = ('返回主页', 'makina')
SHOP = ('查看商店', 'makina 商店')
BAG = ('查看收藏', 'makina 背包')
TITLES = ('查看称号', 'makina 称号')
ACHIEVEMENTS = ('查看成就', 'makina 成就')
THEMES = ('探索', '成绩', '专项', '皇冠', '长期陪伴')


def paginate(rows, requested, size, command):
    total = max(1, (len(rows) + size - 1) // size)
    page = min(requested, total)
    buttons = []
    if page > 1:
        buttons.append(('上一页', f'makina {command} {page - 1}'))
    if page < total:
        buttons.append(('下一页', f'makina {command} {page + 1}'))
    return rows[(page - 1) * size:page * size], f'第 {page}/{total} 页', buttons


def collection_summary(collection):
    count = sum(s.unlocked for f in collection.families for s in f.stages)
    title = next((t.name for t in collection.titles if t.equipped), '')
    return f'已解锁成就 {count} 项' + (f'\n当前称号 · {title}' if title else '')


def achievements(screen):
    families = screen.collection.families
    themes, label, nav = paginate(THEMES, screen.page_index, 1, '成就')
    theme = themes[0]
    lines = [f'真希奈 · 成长成就 · {theme}', label]
    buttons = []
    for f in families:
        if f.theme != theme:
            continue
        stage = next((s for s in f.stages if not s.unlocked), None)
        goal = f'{stage.name} {f.progress}/{stage.threshold}{f.unit}' if stage else '全部达成'
        lines.append(f'{f.number} · {f.name}　{goal}')
        buttons.append((f'{f.name}详情', f'makina 成就详情 {f.number}'))
    return RenderedReply('\n'.join(lines), tuple(buttons + nav + [BAG, HOME]))


def detail(screen):
    families = screen.collection.families
    number = screen.selected_practice
    if number is None:
        family = next((f for f in families if any(not s.unlocked for s in f.stages)), families[0] if families else None)
    else:
        family = next((f for f in families if f.number == number), None)
    if family is None:
        return RenderedReply('没找到这项成就，回列表选一个吧。', (ACHIEVEMENTS, HOME))
    lines = [f'真希奈 · {family.name}', family.rule, f'当前进度 · {family.progress}{family.unit}']
    for stage in family.stages:
        state = '已达成' if stage.unlocked else f'还差 {max(0, stage.threshold - family.progress)}{family.unit}'
        lines.append(f'{stage.name} · {stage.threshold}{family.unit} · {state}' +
                     (f' · 称号「{stage.title}」' if stage.title else ''))
        if stage.inherited:
            lines.append('根据此前已验证的成长记录解锁。')
    return RenderedReply('\n'.join(lines), (ACHIEVEMENTS, BAG, HOME))


def shop(screen):
    rows, label, nav = paginate([t for t in screen.collection.titles if t.price], screen.page_index, 4, '商店')
    lines = ['真希奈 · 星砂商店 · ' + label, f'可用星砂 {screen.profile.sand}']
    buttons = []
    for t in rows:
        lines.append(f'{t.number} · {t.name}　{t.price} 星砂' + (' · 已收藏' if t.acquired else ''))
        buttons.append((t.name, f'makina 商品 {t.number}'))
    return RenderedReply('\n'.join(lines), tuple(buttons + nav + [BAG, HOME]))


def product(screen):
    t = next((t for t in screen.collection.titles if t.number == screen.selected_practice and t.price), None)
    if not t:
        return RenderedReply(COLLECTION_FEEDBACK['missing'], (SHOP, HOME))
    sand = screen.profile.sand
    lines = [f'星砂兑换 · {t.name}', t.description, f'价格 {t.price} 星砂 · 可用 {sand} 星砂']
    buttons = []
    if t.acquired:
        lines.append('已收藏')
        buttons.append(('装备称号', f'makina 装备 {t.number}'))
    elif sand < t.price:
        lines.append(f'还差 {t.price - sand} 星砂。')
    elif screen.collection.needs_review:
        lines.append(f'请先查看「makina 商品 {t.number}」，核对价格后再确认兑换。')
        buttons.append(('核对商品', f'makina 商品 {t.number}'))
    else:
        lines.extend([f'兑换后可用 {sand - t.price} 星砂。', f'确认请发送「makina 兑换 {t.number}」。'])
        buttons.append(('确认兑换', f'makina 兑换 {t.number}'))
    lines.append('永久称号，仅供展示。兑换后可随时装备。')
    return RenderedReply('\n'.join(lines), tuple(buttons + [SHOP, BAG, HOME]))


def inventory(screen):
    command = '背包' if screen.page == 'inventory' else '称号'
    items = sorted((t for t in screen.collection.titles if t.acquired), key=lambda t: t.price is not None)
    rows, label, nav = paginate(items, screen.page_index, 4, command)
    lines = [f'真希奈 · 我的{command} · {label}']
    equipped = next((t.name for t in items if t.equipped), '')
    lines.append('当前称号 · ' + (equipped or '未装备'))
    buttons = []
    group = None
    for t in rows:
        source = '星砂兑换' if t.price else '成就获得'
        if group != source:
            lines.append(source)
            group = source
        lines.extend([f'{t.number} · {t.name}　{t.acquired}' + (' · 已装备' if t.equipped else ''), t.description])
        if not t.equipped:
            buttons.append((f'装备{t.name}', f'makina 装备 {t.number}'))
    if not items:
        lines.append('背包里还没有称号。完成第一项有效练习，就能收下「初见鼓点」。')
    if equipped:
        buttons.append(('卸下称号', 'makina 卸下称号'))
    others = [TITLES if command == '背包' else BAG, SHOP, ACHIEVEMENTS, HOME]
    # At most four equip buttons, one unequip, two page links and three destinations.
    if len(buttons) + len(nav) + len(others) > 10:
        others.remove(ACHIEVEMENTS)
    return RenderedReply('\n'.join(lines), tuple(buttons + nav + others))


PAGES = {'achievements': achievements, 'achievement_detail': detail,
         'shop': shop, 'product': product, 'inventory': inventory, 'titles': inventory}
