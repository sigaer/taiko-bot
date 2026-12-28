"""Picture layouts for achievements, the star-sand shop, the collection and memories."""
from . import art, collection, copy, parts
from .canvas import (BODY, CARD, GROUND, HERO_MUTED, HERO_TEXT, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE,
                     SAND_INK, SAND_TINT, TEAL, TRACK, WIDTH)
from .parts import GOLD, WHITE


def _goal_card(c, y, title, done, total, upcoming, rule=''):
    """One theme or achievement: how many stages are reached and the progress toward the next."""
    mark, top = len(c.ops), y
    x, right = MARGIN + 32, WIDTH - MARGIN - 32
    inner = right - x
    y += 32
    tail, whole = '已达成', f'/ {total}'
    tail_width, whole_width = c.measure(tail, 26), c.measure(whole, 28)
    c.text(right, y + 4, tail, 26, MUTED, anchor='r', line=52)
    c.text(right - tail_width - 10, y + 3, whole, 28, MUTED, anchor='r', line=52)
    c.text(right - tail_width - whole_width - 20, y, str(done), 40, TEAL, 'bold', anchor='r', line=52)
    reserved = tail_width + whole_width + c.measure(str(done), 40, 'bold') + 52
    y += c.text(x, y, c.wrap(title, 40, 'bold', inner - reserved, 1)[0], 40, INK, 'bold', line=52)
    if rule:
        y += 4 + c.paragraph(x, y + 4, rule, 26, MUTED, width=inner, line=38, max_lines=2)
    y += 20
    if upcoming:
        family, stage = upcoming
        progress = f'{family.progress} / {stage.threshold} {family.unit}'
        limit = right - c.measure(progress, 28) - 24
        c.text(right, y + 1, progress, 28, BODY, anchor='r', line=44)
        c.text(x, y + 2, '下一阶段', 26, MUTED, line=44)
        left = x + c.measure('下一阶段', 26) + 12
        name = c.wrap(stage.name, 30, 'bold', limit - left, 1)[0]
        c.text(left, y, name, 30, INK, 'bold', line=44)
        left += c.measure(name, 30, 'bold') + 14
        reward = '称号 · ' + stage.title
        if stage.title and left + c.measure(reward, 26, 'bold') + 32 <= limit:
            c.pill(left, y + 2, reward, SAND_INK, SAND_TINT, h=40, weight='bold', pad=16)
        y += 56
        c.bar(x, y, inner, family.progress / stage.threshold if stage.threshold else 0)
    else:
        c.pill(x, y - 2, '全部达成', TEAL, TRACK, icon='check')
        y += 56
        c.bar(x, y, inner, 1)
    y += 48
    parts.card(c, mark, top, y)
    return y


def achievements(c, screen):
    families = screen.collection.families
    every = [s for f in families for s in f.stages]
    y = parts.header(c, '成长成就', '五个主题 · 永久纪念', '已解锁', str(sum(s.unlocked for s in every)),
                     f'/ {len(every)}') + 20
    for theme in collection.THEMES:
        rows = [f for f in families if f.theme == theme]
        stages = [s for f in rows for s in f.stages]
        upcoming = next(((f, s) for f in rows for s in f.stages if not s.unlocked), None)
        y = _goal_card(c, y + 20, theme, sum(s.unlocked for s in stages), len(stages), upcoming,
                       collection.CROWNS_SINCE if theme == '皇冠' else '')
    return parts.footer(c, y, copy.ACHIEVEMENTS_HINT)


def theme(c, screen):
    themes, label, _ = collection.paginate(collection.THEMES, screen.page_index, 1, '成就')
    rows = [f for f in screen.collection.families if f.theme == themes[0]]
    stages = [s for f in rows for s in f.stages]
    y = parts.header(c, themes[0] + '成就', label, '已达成', str(sum(s.unlocked for s in stages)),
                     f'/ {len(stages)}') + 20
    if themes[0] == '皇冠':
        y += c.paragraph(MARGIN, y, collection.CROWNS_SINCE, 28, TEAL, width=INNER, line=42)
    for f in rows:
        stage = next((s for s in f.stages if not s.unlocked), None)
        y = _goal_card(c, y + 20, f.name, sum(s.unlocked for s in f.stages), len(f.stages),
                       (f, stage) if stage else None, f.rule)
    return parts.footer(c, y, copy.THEME_HINT if rows else '')


def achievement(c, screen):
    family = collection.selected_family(screen)
    current = next((s for s in family.stages if not s.unlocked), None)
    since = '\n' + collection.CROWNS_SINCE if family.theme == '皇冠' else ''
    y = parts.header(c, family.name, family.rule + since, '当前进度', str(family.progress), family.unit) + 40
    left, rail, nodes = MARGIN + 72, MARGIN + 22, []
    x, right = left + 32, WIDTH - MARGIN - 32
    for stage in family.stages:
        mark, top = len(c.ops), y
        y += 28
        if stage.unlocked:
            side = c.pill(right, y, '已达成', TEAL, TRACK, right=True, icon='check')
        else:
            missing = max(0, stage.threshold - family.progress)
            side = c.pill(right, y, f'还差 {missing}{family.unit}', BODY, NEUTRAL, right=True)
        y += c.text(x, y, c.wrap(stage.name, 36, 'bold', right - side - 20 - x, 1)[0], 36, INK, 'bold', line=48)
        y += c.text(x, y, f'目标 · {stage.threshold}{family.unit}', 26, MUTED, line=38)
        if stage.title:
            c.pill(x, y + 12, '称号奖励 · ' + stage.title, SAND_INK, SAND_TINT, h=44, weight='bold', pad=18,
                   icon='sparkle')
            y += 56
        if stage.inherited:
            y += 8 + c.paragraph(x, y + 8, copy.INHERITED, 26, MUTED, width=right - x, line=38)
        if stage is current:
            c.bar(x, y + 20, right - x, family.progress / stage.threshold if stage.threshold else 0)
            y += 36
        y += 28
        parts.card(c, mark, top, y, left=left)
        nodes.append((top + 52, stage))
        y += 16
    if len(nodes) > 1:
        c.rect(rail - 2, nodes[0][0], 4, nodes[-1][0] - nodes[0][0], RULE, 2)
    for center, stage in nodes:
        if stage.unlocked:
            c.circle(rail, center, 22, TEAL)
            c.check(rail, center, 26, WHITE)
        else:
            c.circle(rail, center, 22, WHITE, TEAL if stage is current else '#B9CEC6', 4)
    return y - 16 + MARGIN


def shop(c, screen):
    rows, label, _ = collection.shelf(screen)
    owned = screen.profile.sand
    complete = collection.titles_complete(screen)
    title = collection.TITLES_COLLECTED if complete else '永久收藏'
    y = parts.header(c, '星砂商店', f'{title} · {label}', '可用星砂', str(owned), icon=True) + 40
    if not rows:
        return parts.note(c, y, '货架暂时空着') + MARGIN
    width, height = (INNER - 28) / 2, 380
    for index, t in enumerate(rows):
        x, top = MARGIN + index % 2 * (width + 28), y + index // 2 * (height + 28)
        c.rect(x, top, width, height, CARD, 32)
        style = 'owned' if t.acquired else 'open' if owned >= t.price else 'locked'
        parts.plate(c, x + 32, top + 32, width - 64, 132, t.name, style)
        c.paragraph(x + 32, top + 184, t.description, 26, BODY, width=width - 64, line=38, max_lines=2)
        base, right = top + height - 88, x + width - 32
        used = parts.sand(c, x + 32, base, t.price)
        if t.acquired:
            c.pill(right, base + 2, '已收藏', TEAL, TRACK, h=52, pad=22, right=True, icon='check')
        elif owned >= t.price:
            c.pill(right, base + 2, '可兑换', WHITE, TEAL, h=52, pad=22, weight='bold', right=True)
        else:
            short = f'还差 {t.price - owned} 星砂'
            if c.measure(short, 26) + 44 > width - 64 - used - 16:
                short = '星砂不足'
            c.pill(right, base + 2, short, BODY, NEUTRAL, h=52, pad=22, right=True)
    y += (len(rows) + 1) // 2 * (height + 28) - 28
    hint = '选择「查看称号」就能更换。' if c.clickable else '想换个称号，发「makina 称号」。'
    return parts.footer(c, y, hint if complete else copy.SHOP_HINT)


def product(c, screen):
    t, owned = collection.selected_product(screen), screen.profile.sand
    y = parts.crumb(c, '星砂商店 · 称号')
    mark, top = len(c.ops), y
    x, right = MARGIN + 48, WIDTH - MARGIN - 48
    inner = right - x
    y += 48
    parts.plate(c, x, y, inner, 200, t.name, 'owned' if t.acquired else 'open', 56)
    y += 232
    c.pill(x, y, '永久称号', TEAL, MINT, h=52, pad=22)
    if t.acquired:
        c.pill(right, y, '已收藏', TEAL, TRACK, h=52, pad=22, right=True, icon='check')
    else:
        c.pill(right, y, '未拥有', BODY, NEUTRAL, h=52, pad=22, right=True)
    y += 76
    y += c.paragraph(x, y, t.description, 30, BODY, width=inner, line=46) + 32
    half = (inner - 20) / 2
    c.rect(x, y, half, 148, SAND_TINT, 24)
    c.text(x + 28, y + 22, '兑换价格', 26, SAND_INK, line=36)
    parts.sand(c, x + 28, y + 66, t.price, 48, SAND_INK)
    c.rect(x + half + 20, y, half, 148, GROUND, 24)
    c.text(x + half + 48, y + 22, '当前余额', 26, MUTED, line=36)
    parts.sand(c, x + half + 48, y + 66, owned, 48)
    y += 176
    y += c.paragraph(x, y, collection.balance_line(t, owned), 30, INK, 'bold', inner, line=46) + 8
    y += c.text(x, y, '永久保留，可随时装备', 26, MUTED, line=38) + 48
    parts.card(c, mark, top, y, 36)
    return y + MARGIN


def inventory(c, screen):
    command, items, equipped, rows, label, _ = collection.shelf_owned(screen)
    y = parts.header(c, '我的' + command, f'称号 {len(items)} 个 · {label}') + 40
    if not items:
        return parts.note(c, y, '第一件称号会放在这里', '完成第一项有效练习，就能收下「初见鼓点」。') + MARGIN
    mark, top = len(c.ops), y
    x, right = MARGIN + 40, WIDTH - MARGIN - 40
    y += 40
    if equipped:
        source, dated = collection.origin(equipped)
        y += c.text(x, y, '当前称号', 26, HERO_MUTED, line=36) + 8
        c.sparkle(x + 20, y + 36, 40, GOLD)
        y += c.text(x + 56, y, c.wrap(equipped.name, 56, 'heavy', right - x - 56, 1)[0], 56, WHITE, 'heavy',
                    line=72) + 12
        y += c.paragraph(x, y, equipped.description, 28, HERO_TEXT, width=right - x, line=42, max_lines=3) + 24
        used = c.pill(x, y, source, HERO_TEXT, '#2B6E64', h=52, pad=22)
        c.pill(x + used + 14, y, f'{dated} {equipped.acquired}', HERO_TEXT, '#2B6E64', h=52, pad=22)
        c.pill(right, y, '已装备', SAND_INK, SAND_TINT, h=52, pad=24, weight='bold', right=True)
        y += 92
        parts.card(c, mark, top, y, 36, fill=TEAL)
    else:
        y += c.text(x, y, '当前称号', 26, MUTED, line=36) + 8
        y += c.text(x, y, '未装备', 48, INK, 'heavy', line=64) + 40
        parts.card(c, mark, top, y, 36)
    others = [t for t in rows if not t.equipped]
    if others:
        y = parts.section(c, y + 40, '其他收藏' if equipped else '全部收藏', f'{len(items) - bool(equipped)} 件')
    for t in others:
        top = y + 20
        c.rect(MARGIN, top, INNER, 196, CARD, 28)
        parts.plate(c, MARGIN + 32, top + 32, 300, 132, t.name, 'open', 34)
        side = c.pill(WIDTH - MARGIN - 32, top + 72, '可装备', BODY, NEUTRAL, h=52, pad=22, right=True)
        left = MARGIN + 360
        width = WIDTH - MARGIN - 32 - side - 24 - left
        source, dated = collection.origin(t)
        lines = [(line, BODY) for line in c.wrap(t.description, 26, 'medium', width, 2)]
        lines += [(line, MUTED) for line in c.wrap(f'{source} · {dated} {t.acquired}', 26, 'medium', width, 2)]
        line_y = top + (196 - len(lines) * 38) / 2
        for line, color in lines:
            line_y += c.text(left, line_y, line, 26, color, line=38)
        y = top + 196
    return parts.footer(c, y, copy.INVENTORY_HINT if others else '')


def memories(c, screen):
    every = screen.collection.memories
    rows, label, _ = collection.paginate(every, screen.page_index, 4, '回忆')
    y = parts.header(c, '成长回忆', f'已收录 {len(every)} 段 · {label}') + 40
    if not rows:
        return parts.note(c, y, '第一页，留给我们的初次练习', copy.MEMORIES_EMPTY) + MARGIN
    left, rail, nodes = MARGIN + 64, MARGIN + 16, []
    x, width = left + 32, WIDTH - MARGIN - left - 64
    for m in rows:
        mark, top = len(c.ops), y
        y += 28
        y += c.text(x, y, m.date, 26, TEAL, 'bold', line=38)
        y += c.paragraph(x, y, m.name, 38, INK, 'bold', width, line=52, max_lines=2) + 4
        y += c.paragraph(x, y, m.description, 28, BODY, width=width, line=42) + 28
        parts.card(c, mark, top, y, left=left)
        nodes.append(top + 47)
        y += 20
    if len(nodes) > 1:  # A single memory needs a dot only. A zero-height connector is invalid in Pillow.
        c.rect(rail - 2, nodes[0], 4, nodes[-1] - nodes[0], RULE, 2)
    for center in nodes:
        c.circle(rail, center, 12, TEAL, GROUND, 3)
    return parts.footer(c, y - 20, copy.MEMORIES_HINT)


def memory(c, screen):
    row = collection.selected_memory(screen)
    y = memory_card(c, parts.crumb(c, '成长纪念册'), row)
    return (parts.bubble(c, y + 28, row.companion) if row.companion else y) + MARGIN


def memory_card(c, y, row):
    """One keepsake in the equipped frame; returns its bottom."""
    mark, top = len(c.ops), y
    x, inner = MARGIN + 48, INNER - 96
    y += 48
    c.pill(x, y, row.date, TEAL, MINT, h=52, pad=22, weight='bold')
    y += 76
    y += c.paragraph(x, y, row.name, 56, INK, 'heavy', inner, line=72, max_lines=2) + 16
    y += c.paragraph(x, y, row.description, 30, BODY, width=inner, line=46)
    if row.context:
        c.rect(x, y + 32, inner, 2, '#E3EAE6')
        y += 66
        y += c.text(x, y, '一起留下的记录', 26, MUTED, line=38) + 8
        y += c.paragraph(x, y, row.context, 34, INK, 'bold', inner, line=50)
    y += 48
    parts.card(c, mark, top, y, 36)
    art.frame(c, (MARGIN, top, WIDTH - MARGIN, y), c.theme.frame)
    return y


PAGES = {'achievements': achievements, 'theme': theme, 'achievement_detail': achievement, 'shop': shop,
         'product': product, 'inventory': inventory, 'titles': inventory, 'memories': memories,
         'memory_detail': memory}
