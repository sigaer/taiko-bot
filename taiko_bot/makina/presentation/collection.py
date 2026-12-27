"""Collection cards and their matching QQ actions use the same selected rows."""
from . import copy
from .models import Card, Panel, RenderedReply

HOME = ('返回主页', 'makina')
SHOP = ('查看商店', 'makina 商店')
BAG = ('查看收藏', 'makina 背包')
TITLES = ('查看称号', 'makina 称号')
ACHIEVEMENTS = ('查看成就', 'makina 成就')
MEMORIES = ('纪念册', 'makina 回忆')
LEGACY = ('太鼓履历', 'makina 履历')
PERSONAL = ('个人回忆', 'makina 个人回忆')
TITLES_COLLECTED = '常驻称号已集齐'
THEMES = ('探索', '成绩', '专项', '皇冠', '长期陪伴')
CROWNS_SINCE = '从认识真希奈那天起算，以前的皇冠在「太鼓履历」。'


def paginate(rows, requested, size, command):
    total = max(1, (len(rows) + size - 1) // size)
    page = min(requested, total)
    buttons = []
    if page > 1:
        buttons.append(('上一页', f'makina {command} {page - 1}'))
    if page < total:
        buttons.append(('下一页', f'makina {command} {page + 1}'))
    return rows[(page - 1) * size:page * size], f'第 {page}/{total} 页', buttons


def picture(title, subtitle, panels, buttons, caption='', *, timeline=False):
    card = Card(title, subtitle, tuple(panels), timeline)
    return RenderedReply(card.transcript(), tuple(buttons), card, caption)


def collection_summary(collection):
    count = sum(s.unlocked for f in collection.families for s in f.stages)
    title = next((t.name for t in collection.titles if t.equipped), '未装备')
    return f'已解锁成就 {count} 项 · 称号 {sum(bool(t.acquired) for t in collection.titles)} 个\n当前称号 · {title}'


def achievements(screen):
    panels, links = [], []
    for i, theme in enumerate(THEMES, 1):
        families = [f for f in screen.collection.families if f.theme == theme]
        stages = [s for f in families for s in f.stages]
        done = sum(s.unlocked for s in stages)
        upcoming = next(((f, s) for f in families for s in f.stages if not s.unlocked), None)
        goal = '全部达成'
        if upcoming:
            f, s = upcoming
            goal = f'下一阶段 · {s.name}　{f.progress}/{s.threshold}{f.unit}'
        if theme == '皇冠':
            goal += '\n' + CROWNS_SINCE
        panels.append(Panel('成长主题', theme, goal, f'{done}/{len(stages)} 已达成', done == len(stages),
                            (done, len(stages))))
        links.append((theme + '成就', f'makina 成就 {i}'))
    return picture('成长成就', '五个主题 · 永久纪念', panels, links + [BAG, HOME])


def theme(screen):
    themes, label, nav = paginate(THEMES, screen.page_index, 1, '成就')
    panels, buttons = [], []
    for f in screen.collection.families:
        if f.theme != themes[0]:
            continue
        stage = next((s for s in f.stages if not s.unlocked), None)
        goal = f'下一阶段 · {stage.name}　{f.progress}/{stage.threshold}{f.unit}' if stage else '全部达成'
        done = sum(s.unlocked for s in f.stages)
        panels.append(Panel('成就', f.name, goal, f'{done}/{len(f.stages)} 已达成', stage is None,
                            (done, len(f.stages))))
        buttons.append((f'{f.name}详情', f'makina 成就详情 {f.number}'))
    crowns = themes[0] == '皇冠'
    return picture(themes[0] + '成就', label + ('\n' + CROWNS_SINCE if crowns else ''), panels,
                   buttons + nav + ([LEGACY] if crowns else []) + [ACHIEVEMENTS, HOME])


def selected_family(screen):
    families = screen.collection.families
    number = screen.selected_practice
    if number is None:
        return next((f for f in families if any(not s.unlocked for s in f.stages)), families[0] if families else None)
    return next((f for f in families if f.number == number), None)


def detail(screen):
    family = selected_family(screen)
    if family is None:
        return RenderedReply('没找到这项成就，回列表选一个吧。', (ACHIEVEMENTS, HOME))
    panels = []
    for stage in family.stages:
        state = '已达成' if stage.unlocked else f'还差 {max(0, stage.threshold - family.progress)}{family.unit}'
        description = f'称号奖励 · {stage.title}' if stage.title else ''
        if stage.inherited:
            description += '\n' + copy.INHERITED
        panels.append(Panel(f'目标 · {stage.threshold}{family.unit}', stage.name, description.strip(),
                            state, stage.unlocked, (family.progress, stage.threshold)))
    return picture(family.name, f'{family.rule}\n当前进度 · {family.progress}{family.unit}' + ('\n' + CROWNS_SINCE if family.theme == '皇冠' else ''), panels,
                   [(family.theme + '成就', f'makina 成就 {THEMES.index(family.theme)+1}'), ACHIEVEMENTS, BAG, HOME])


def shelf(screen):
    # Cheapest first; the public numbers stay with their titles.
    return paginate(sorted((t for t in screen.collection.titles if t.price), key=lambda t: t.price),
                    screen.page_index, 4, '商店')


def titles_complete(screen):
    titles = [t for t in screen.collection.titles if t.price]
    return bool(titles) and all(t.acquired for t in titles)


def shop(screen):
    rows, label, nav = shelf(screen)
    panels = [Panel(f'商品 {t.number} · {t.price} 星砂', t.name, t.description,
                    '已收藏' if t.acquired else '未拥有', bool(t.acquired)) for t in rows]
    if not panels:
        panels.append(Panel('商店', '货架暂时空着'))
    buttons = [(t.name, f'makina 商品 {t.number}') for t in rows] + nav
    buttons += [('装扮商店', 'makina 商店 装扮'), ('我的衣橱', 'makina 衣橱')]
    if titles_complete(screen):
        label = TITLES_COLLECTED + ' · ' + label
        buttons.insert(0, TITLES)
    else:
        buttons.append(BAG)
    return picture('星砂商店', f'可用星砂 {screen.profile.sand}　·　{label}', panels, buttons + [HOME])


def selected_product(screen):
    return next((t for t in screen.collection.titles if t.number == screen.selected_practice and t.price), None)


def balance_line(t, sand):
    if t.acquired:
        return f'已收藏，无需再次兑换。余额仍为 {sand} 星砂。'
    if sand < t.price:
        return f'还差 {t.price - sand} 星砂，暂时无法兑换。'
    return f'兑换后可用 {sand - t.price} 星砂。'


def product(screen):
    t = selected_product(screen)
    if not t:
        return RenderedReply('没找到这件商品，回商店看看吧。', (SHOP, HOME))
    sand = screen.profile.sand
    buttons = []
    caption = ''
    balance = balance_line(t, sand)
    if t.acquired:
        if not t.equipped:
            buttons.append(('装备称号', f'makina 装备 {t.number}'))
    elif sand < t.price:
        caption = balance
    else:
        if screen.collection.needs_review:
            caption = '请重新核对商品价格后再确认兑换。'
            buttons.append(('核对商品', f'makina 商品 {t.number}'))
        else:
            caption = f'用 {t.price} 星砂兑换「{t.name}」？确认请发送「makina 兑换 {t.number}」。'
            buttons.append(('确认兑换', f'makina 兑换 {t.number}'))
    panels = [Panel('永久称号', t.name, t.description, '已收藏' if t.acquired else '未拥有', bool(t.acquired)),
              Panel('兑换价格', f'{t.price} 星砂', f'当前余额 · {sand} 星砂\n{balance}'),
              Panel('收藏说明', '永久保留，可随时装备')]
    return picture('称号详情', f'商品 {t.number}', panels, buttons + [SHOP, BAG, HOME], caption)


def origin(t):
    """Where a collected title came from, and the wording for its date."""
    source = t.source or ('星砂兑换' if t.price else '成长成就')
    return source, '称号收录于' if t.source == '履历里程碑' else '获得于'


def shelf_owned(screen):
    command = '背包' if screen.page == 'inventory' else '称号'
    items = sorted((t for t in screen.collection.titles if t.acquired), key=lambda t: t.price is not None)
    equipped = next((t for t in items if t.equipped), None)
    other = [t for t in items if command == '背包' or not t.equipped]
    return (command, items, equipped) + paginate(other, screen.page_index, 4, command)


def inventory(screen):
    command, items, equipped, rows, label, nav = shelf_owned(screen)
    panels, buttons = [], []
    if command == '称号':
        panels.append(Panel('当前称号', equipped.name if equipped else '未装备',
                            equipped.description if equipped else '', '已装备' if equipped else '', bool(equipped)))
    for t in rows:
        source, date_label = origin(t)
        panels.append(Panel(source, t.name,
                            f'{t.description}\n{date_label} {t.acquired}', '已装备' if t.equipped else '可装备', t.equipped))
        if not t.equipped:
            buttons.append((f'装备{t.name}', f'makina 装备 {t.number}'))
    if not items:
        panels.append(Panel('收藏', '第一件称号会放在这里', '完成第一项有效练习，就能收下「初见鼓点」。'))
    if equipped:
        buttons.append(('卸下称号', 'makina 卸下称号'))
    return picture('我的' + command, f'称号 {len(items)} 个　·　{label}', panels,
                   buttons + nav + [TITLES if command == '背包' else BAG, SHOP, HOME])


def equip_prompt(screen):
    if screen.page == 'unequip_prompt':
        t = next((t for t in screen.collection.titles if t.equipped), None)
        if t:
            return RenderedReply(f'要卸下「{t.name}」吗？称号会留在背包里。', (('确认卸下', 'makina 卸下称号'), TITLES))
        return RenderedReply('当前还没有装备称号。', (TITLES, HOME))
    t = next((t for t in screen.collection.titles if t.number == screen.selected_practice and t.acquired), None)
    if not t:
        return RenderedReply('还没有收藏这个称号。', (BAG, HOME))
    return RenderedReply(f'要在主页戴上「{t.name}」吗？', (('确认装备', f'makina 装备 {t.number}'), TITLES))


def selected_memory(screen):
    selected = screen.selected_practice
    return next((m for m in screen.collection.memories if selected is None or m.number == selected), None)


def memory_page(screen):
    memories = screen.collection.memories
    if screen.page == 'memory_detail':
        row = selected_memory(screen)
        if not row:
            return RenderedReply('这一段回忆还没有收录。', (MEMORIES, HOME))
        panels = [Panel('发生时间', row.date, row.description)]
        if row.context:
            panels.append(Panel('一起留下的记录', row.context))
        panels.append(Panel('真希奈说', row.companion))
        return picture(row.name, '成长纪念册', panels, [MEMORIES, HOME])
    rows, label, nav = paginate(memories, screen.page_index, 4, '回忆')
    panels = [Panel(m.date, m.name, m.description) for m in rows]
    if not panels:
        panels.append(Panel('成长纪念册', '第一页，留给我们的初次练习', copy.MEMORIES_EMPTY))
    buttons = [(m.name, f'makina 回忆详情 {m.number}') for m in rows]
    return picture('成长回忆', f'已收录 {len(memories)} 段　·　{label}', panels, buttons + nav + [PERSONAL, ('查看本周练习', 'makina 任务'), HOME],
                   timeline=bool(rows))


PAGES = {'achievements': achievements, 'theme': theme, 'achievement_detail': detail,
         'shop': shop, 'product': product, 'inventory': inventory, 'titles': inventory,
         'equip_prompt': equip_prompt, 'unequip_prompt': equip_prompt, 'memories': memory_page, 'memory_detail': memory_page}
