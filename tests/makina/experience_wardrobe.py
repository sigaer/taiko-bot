"""Walk a synthetic player through the wardrobe and save every reply. python tests/makina/experience_wardrobe.py [art]"""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'), str(Path(__file__).resolve().parent)]

from experience_r2 import Room, save
from taiko_bot.makina import wardrobe_catalog as shelf
from taiko_bot.makina.presentation import art, parts
from taiko_bot.makina.presentation.canvas import CARD, GROUND, INK, MARGIN, WIDTH, Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font
from taiko_bot.makina.presentation.theme import ThemeDisplay
from taiko_bot.makina.reward_weeks import WEEK, week_start


def savings(world, sand, weeks=4):
    """Past income in the synthetic ledger, one row per complete week. The rules of the current week are reused."""
    now = week_start(world.now)
    with world.engine.ledger.transaction() as c:
        player = world.fx.player
        c.execute('UPDATE player SET created_at=? WHERE player=?', (now - weeks * WEEK, player))
        for i in range(1, weeks + 1):
            week = now - i * WEEK
            c.execute('INSERT INTO cycle SELECT player,?,?,?,frozen_publication,rules,starting_crowns,original_cap,'
                      'closed_at FROM cycle WHERE player=? AND week=?', (week, week + WEEK, week + WEEK, player, now))
            c.execute('INSERT INTO reward(player,week,kind,entitlement,exp,sand,bond,at,reason,reference,rule_version,'
                      "normalization_version) VALUES(?,?,'WeeklyTier','synthetic',0,?,0,?,'','','','')",
                      (player, week, sand // weeks, week + 3600))
        c.execute('UPDATE profile SET sand=sand+? WHERE player=?', (sand // weeks * weeks, player))


STEPS = ('makina 商店', 'makina 商店 装扮', 'makina 衣橱', 'makina 收藏目标', 'makina 商店 配色', 'makina 商店 背景',
         'makina 商店 边框', 'makina 商店 表情', 'makina 商店 服装', 'makina 试穿 304', 'makina 收藏目标 304',
         'makina 主题', 'makina 试穿 301', 'makina 商品 301', 'makina 兑换 301', 'makina 装备 301', 'makina',
         'makina 试穿 251 231', 'makina 试穿 243', 'makina 试穿 252', 'makina 档案商店', 'makina 主题 2',
         'makina 试穿 201', 'makina 试穿 999')
RICH = ('makina 商品 300', 'makina 兑换 300', 'makina 装备 300', 'makina', 'makina 衣橱', 'makina 衣橱 配色',
        'makina 主题', 'makina 装备 305', 'makina 背包', 'makina 卸下 背景', 'makina 回忆详情 1', 'makina 周计划')


async def walk(directory):
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        world = Room(root)
        await world.two_gold()
        world.now = shelf.THEMES[0].start + 34*3600
        await world.reply('makina')
        savings(world, 420)
        for number, command in enumerate((*STEPS, None, *RICH), 1):
            if command is None:
                savings_more(world)
                continue
            start = perf_counter()
            reply = await world.reply(command)
            save(reply, directory, f'{number:02}')
            print(f'{number:02} {command} {(perf_counter() - start) * 1000:.0f}ms', len(reply.controls))


def savings_more(world, sand=3000):
    with world.engine.ledger.transaction() as c:
        c.execute('INSERT INTO reward(player,week,kind,entitlement,exp,sand,bond,at,reason,reference,rule_version,'
                  "normalization_version) VALUES(?,?,'WeeklyTier','synthetic-more',0,?,0,?,'','','','')",
                  (world.fx.player, week_start(world.now), sand, world.now))
        c.execute('UPDATE profile SET sand=sand+? WHERE player=?', (sand, world.fx.player))


def sheets(directory):
    """Contact sheets of every scene, frame, face, outfit and palette."""
    fonts = Fonts(available_font('/unused'))
    directory.mkdir(parents=True, exist_ok=True)

    def grid(name, items, columns, w, h, paint):
        c = Canvas(fonts)
        for i, item in enumerate(items):
            x, y = MARGIN / 2 + i % columns * (w + 16), 24 + i // columns * (h + 60)
            paint(c, x, y, item)
            c.text(x, y + h + 4, shelf.BY_ID[item].name + ' ' + str(shelf.BY_ID[item].number), 26, INK, line=40)
        rows = -(-len(items) // columns)
        (directory / (name + '.png')).write_bytes(c.render(rows * (h + 60) + 48).getvalue())

    grid('scenes', art.SCENES, 1, 992, 390, lambda c, x, y, n: (
        c.image(x, y, 992, 391, art.scene(n, '#1F5C53', 410)), c.image(x + 856 * .954 - 98, y + 38, 187, 303, parts.makina())))
    grid('frames', art.FRAMES, 2, 480, 220, lambda c, x, y, n: (
        c.rect(x, y, 480, 220, CARD, 36), art.frame(c, (x, y, x + 480, y + 220), n)))
    grid('faces', art.EXPRESSIONS, 3, 310, 310, lambda c, x, y, n: (
        c.rect(x, y, 310, 310, CARD), c.image(x, y, 310, 310, art.portrait(n), crop=(46, 10, 156, 120))))
    grid('outfits', art.OUTFITS, 3, 310, 504, lambda c, x, y, n: (
        c.rect(x, y, 310, 504, CARD), c.image(x, y, 310, 504, art.portrait('', n))))


def review(directory):
    """Small copies for a slow connection."""
    from PIL import Image
    for path in sorted(directory.rglob('*.png')):
        with Image.open(path) as image:
            image.convert('RGB').resize((676, round(image.height * .65)), Image.LANCZOS).save(
                directory / 'review' / f'{path.parent.name}-{path.stem}.jpg', quality=80)


if __name__ == '__main__':
    out = Path(os.environ['QA_EVIDENCE_DIR'])
    sheets(out / 'art')
    if 'art' not in sys.argv:
        asyncio.run(walk(out / 'walk'))
    (out / 'review').mkdir()
    review(out)
