"""Portrait, one next action and two distinct reward tracks on the shared Makina canvas."""
from . import art, companion, copy, parts
from .inline import gains
from .canvas import (BODY, CARD, CORAL, GROUND, HERO_MUTED, HERO_TEXT, INK, INNER, MARGIN, MINT,
                     MUTED, RULE, SAND_INK, SAND_TEXT, SAND_TINT, TEAL, TEAL_SOFT, WIDTH)

X, RIGHT, ROOM = MARGIN + 36, WIDTH - MARGIN - 36, INNER - 72


def _reaction(c, y, text):
    """Prefer two intact phrases to a hanging punctuation mark or a split number."""
    width = 620
    for size in (34, 32, 30):
        if c.measure(text, size, 'bold') <= width:
            return c.text(MARGIN, y, text, size, CARD, 'bold', line=50)
        breaks = []
        for i, char in enumerate(text[:-1], 1):
            if char not in '，！。？、…':
                continue
            a, b = text[:i], text[i:].lstrip()
            left, right = c.measure(a, size, 'bold'), c.measure(b, size, 'bold')
            if max(left, right) <= width:
                breaks.append((abs(left - right), a, b))
        if breaks:
            _, first, second = min(breaks)
            return c.paragraph(MARGIN, y, first + '\n' + second, size, CARD, 'bold', width, 48)
    return c.paragraph(MARGIN, y, text, 30, CARD, 'bold', width, 46)


def _settlement_title(c, y, screen):
    c.text(MARGIN, y, screen.companion.title, 50, CARD, 'heavy', line=66)
    if screen.companion.pending_history or (screen.companion.moment and not screen.notice.completed):
        return
    number = str(screen.notice.completed)
    left = MARGIN + 240
    if screen.notice.completed:
        prefix, _, suffix = copy.notice_text(screen.notice).partition(number)
        c.text(left, y + 4, prefix, 26, HERO_TEXT, line=62)
        left += c.measure(prefix, 26)
    else:
        suffix = ' 次新记录'
    c.text(left, y, number, 40, parts.GOLD, 'heavy', line=66)
    c.text(left + c.measure(number, 40, 'heavy'), y + 4, suffix, 26, HERO_TEXT, line=62)


def _song(c, x, y, name, size, color, width):
    # The catalog already bounds the name. Keep suffixes distinguishing two
    # editions of a song, even when the full name needs a third line.
    if c.measure(name, size, 'heavy') > width * 2:
        size = 36
    return c.paragraph(x, y, name, size, color, 'heavy', width, size + 14)


def _hero(c, screen):
    info = screen.companion
    moment = info.moment
    mark = len(c.ops)
    parts.eyebrow(c, 38, 590, color=HERO_MUTED, name_color=CARD, rule=TEAL_SOFT)
    y = 88
    if screen.page == 'settle':
        _settlement_title(c, y, screen)
        y += 76
    elif not moment:
        y += c.text(MARGIN, y, info.title, 58, CARD, 'heavy', line=78) + 10
    if info.fact:
        y += c.paragraph(MARGIN, y, info.fact, 29, HERO_TEXT, 'bold', 610, 42) + 12
    if moment:
        y += c.paragraph(MARGIN, y, moment.date + ' · ' + parts.meta(moment.chart),
                         27, HERO_MUTED, width=615, line=39) + 8
        y += _song(c, MARGIN, y, moment.chart.name, 42, CARD, 620) + 8
        result = moment.result.replace(' · 个人最佳', '\n个人最佳')
        y += c.paragraph(MARGIN, y, result, 32, HERO_TEXT, 'bold', 620, 46) + 18
    y += _reaction(c, y, info.reaction)
    bottom = max(356, y + 62)
    center = bottom / 2
    foreground = c.ops[mark:]
    del c.ops[mark:]
    art.background(c, c.theme.background, bottom)
    c.rect(0, bottom, WIDTH, 6200, GROUND)
    portrait = parts.makina()
    if portrait is not None:
        c.image(758, center - 159, 196, 318, portrait)
    c.sparkle(727, center - 102, 26, parts.GOLD)
    c.sparkle(974, center + 91, 18, parts.GOLD)
    c.ops.extend(foreground)
    return bottom


def _goal(c, y, row, title, *, same=False):
    c.text(X, y, title, 28, TEAL, 'bold', line=46)
    c.pill(RIGHT, y, parts.meta(row.chart, row.level), TEAL, MINT, right=True, h=46, size=26)
    y += 60
    if not same:
        y += _song(c, X, y, row.chart.name, 40, INK, ROOM) + 8
    if row.reading:
        y += c.paragraph(X, y, row.reading, 28, MUTED, width=ROOM, line=42) + 4
    y += 12
    for value, color, fill in ((row.ordinary, TEAL, MINT), (row.gold, SAND_INK, SAND_TINT)):
        head, _, body = value.partition(' · ')
        c.pill(X, y, head, color, fill, size=26, weight='bold')
        y += max(48, c.paragraph(X + 164, y, body, 30, INK, 'bold', ROOM - 164, 48)) + 12
    if row.focus:
        y += c.paragraph(X, y + 6, row.focus, 28, TEAL, 'bold', ROOM, 42) + 9
    if row.benefit:
        y += c.paragraph(X, y + 6, row.benefit, 27, SAND_TEXT, 'bold', ROOM, 40) + 9
    return y


def _step(c, y, info, *, after_play=False):
    if not info.primary:
        back = '想回来时，点「返回主页」就好。' if c.clickable else '想回来时，发「makina」就好。'
        return y + c.paragraph(X, y, back, 28, TEAL, width=ROOM)
    label, command = info.primary
    from ..interaction import portable
    title = '下一步 · ' + label
    action = '发送「' + command + '」' if portable(command) else '请查看当前选项'
    if c.clickable:
        action = '点下方按钮'
    if c.measure(title, 31, 'bold') + c.measure(action, 29) > ROOM - 84:
        c.rect(X, y, ROOM, 126, TEAL, 20)
        c.text(X + 28, y + 14, title, 31, CARD, 'bold', line=46)
        c.text(X + 28, y + 62, action, 29, CARD, line=46)
        y += 126
    else:
        c.rect(X, y, ROOM, 84, TEAL, 20)
        c.text(X + 28, y, title, 31, CARD, 'bold', line=84)
        c.text(RIGHT - 28, y, action, 29, CARD, anchor='r', line=84)
        y += 84
    instruction = '更新完成后发「makina 结算」看结果。' if after_play else info.instruction
    if c.clickable and instruction:
        from .inline import clickable
        instruction = clickable(instruction, ())
    if instruction:
        y += 17 + c.paragraph(X, y + 17, instruction, 29, BODY, width=ROOM, line=43)
    return y


def _action(c, y, screen):
    info = screen.companion
    top, mark = y, len(c.ops)
    y += 24
    notice = companion.notice(screen)
    if screen.page == 'settle' and screen.notice.completed and not info.pending_history:
        notice = ''  # already in the heading
    earned = gains(screen)
    if earned or info.credits:
        y += c.text(X, y, '本次收获', 34, TEAL, 'heavy', line=50)
    if notice:
        y += c.paragraph(X, y, notice, 28, BODY, width=ROOM, line=41)
    if info.credits:
        y += c.paragraph(X, y, info.credits, 29, TEAL, 'bold', ROOM, 42)
    for line in earned:
        y += c.paragraph(X, y, line, 30, INK, width=ROOM, line=44)
    if screen.page == 'settle' and (limit := companion.full_notice(screen)):
        y += c.paragraph(X, y, limit, 28, BODY, width=ROOM, line=42)
    if info.options:
        row = info.options[0]
        same = info.continue_chart
        title = '接着练这张谱' if same else ('热身候选' if screen.page == 'chat' else '下一首 · 推荐目标')
        if screen.page == 'home':
            # The two thresholds, conditions and bonus details stay on 适用目标.
            if earned or info.credits or notice:
                c.rect(X, y + 13, ROOM, 2, RULE)
                y += 26
            y += c.paragraph(X, y, title + ' · ' + parts.meta(row.chart, row.level), 29, TEAL, 'bold', ROOM, 44)
            if not same:
                y += _song(c, X, y, row.chart.name, 40, INK, ROOM)
        else:
            y = _goal(c, y + 16, row, title, same=same)
    if y > top + 24:
        y += 18
    y = _step(c, y, info, after_play=bool(info.options and info.topic == '热身')) + 24
    parts.card(c, mark, top, y, 30)
    return y


def _dashboard(c, y, screen):
    p = screen.profile
    y += 18
    for text, _, command in screen.hints:
        hint = text
        y += c.paragraph(MARGIN, y, hint, 29, TEAL, 'bold', INNER, 43) + 4
    if screen.hints:
        y += 12
    if companion.started(screen):
        amount = screen.week.growth
        budget = companion.allowance(screen)[0]
        y += c.paragraph(MARGIN, y, f'本周成长 {amount}/100　{budget}', 30, INK, 'bold', INNER, 46)
        c.bar(MARGIN, y + 6, INNER, amount / 100, h=12)
        y += 28
        if (warning := companion.full_notice(screen)):
            y += c.paragraph(MARGIN, y, warning, 28, BODY, width=INNER, line=42)
    if screen.bonus:
        # The receipt can include these two events even when a different
        # breakthrough led the page. Keep both completed awards visible.
        completed = [f'{e.name} +{e.amount}' for e in screen.bonus.extras
                     if e.done and e.name in ('三档齐鸣', '金色三重奏')]
        if completed:
            y += c.paragraph(MARGIN, y, '本周已得 · ' + '　'.join(completed), 28, SAND_TEXT, width=INNER, line=42)
    stats = f'成长等级 {p.level}　羁绊等级 {p.bond_level}　可用星砂 {p.sand:,}'
    y += c.paragraph(MARGIN, y, stats, 31, TEAL, 'bold', INNER, 48)
    worn = next((t.name for t in screen.collection.titles if t.equipped), '')
    if worn:
        y += c.paragraph(MARGIN, y, '当前称号 · ' + worn, 29, INK, 'bold', INNER, 44)
    footer = '本周成长里可以看加成，更多玩法里可以看全部分类。' if c.clickable else '「makina 周计划」看加成　「makina 更多」看全部玩法'
    return y + c.paragraph(MARGIN, y, footer, 27, MUTED, width=INNER, line=42)


def _weekly(c, y, screen, *, common=''):
    if not screen.bonus:
        return y
    mark, top = len(c.ops), y + 24
    y = top + 28
    c.text(X, y, '本周加成', 32, INK, 'bold', line=46)
    y += 62
    for extra in companion.featured_extras(screen):
        color = TEAL if extra.done else BODY if screen.companion.self_only else SAND_TEXT
        c.text(X, y, extra.name, 28, INK, 'bold', line=56)
        c.text(X + 166, y, extra.progress, 31, color, 'heavy', line=56)
        hint = companion.extra_hint(extra)
        c.text(RIGHT, y, hint, 27, color, anchor='r', line=56)
        y += 56
    note = '周加成 · 经验和星砂同额'
    if screen.companion.self_only:
        note += ' · 推荐目标奖励另计'
    y += 8 + c.text(X, y + 8, note, 28, MUTED, line=40)
    if common:
        y += 10 + c.paragraph(X, y + 10, common, 27, SAND_TEXT, 'bold', ROOM, 40)
    y += 28
    parts.card(c, mark, top, y, 30)
    return y


def front(c, screen):
    y = _action(c, _hero(c, screen) - 24, screen)
    if screen.page == 'home':
        y = _dashboard(c, y, screen)
    elif screen.page != 'chat':
        y = _weekly(c, y, screen)
    return y + MARGIN


def suggestions(c, screen):
    info = screen.companion
    rows, heading, common, links = companion.suggestions(screen)
    y = parts.header(c, info.title, heading) + 8
    if links:
        y += c.paragraph(MARGIN, y, companion.turn_page(links), 26, TEAL, width=INNER, line=39)
    y = _weekly(c, y, screen, common=common)
    for number, row in enumerate(rows, 1):
        mark, top = len(c.ops), y + 24
        y = _goal(c, top + 32, row, f'第 {number} 首 · 推荐目标') + 22
        parts.card(c, mark, top, y, 30)
    y = _step(c, y + 32, info, after_play=bool(rows and info.update and info.primary[1] == info.update))
    return y + MARGIN
