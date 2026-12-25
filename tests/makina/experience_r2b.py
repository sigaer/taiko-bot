"""Play the second R2 round with synthetic accounts, or walk every button and write an offline, clickable review.

    experience_r2b.py --play 综合练习:13        read commands from the terminal
    experience_r2b.py --review                  write review/index.html for the prepared accounts

Every reply comes from the real command path. Scores are only changed by a new synthetic publication.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'), str(Path(__file__).resolve().parent)]

from lifecycle_r2b import DAY, PLAYERS, START, WEEK, Life
from taiko_bot.makina.presentation.copy import HELP
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.qq import parse

# Account, weeks lived before the review, and what it is good for looking at.
SCENES = (('新玩家', 0, '第一天，还没有成绩'), ('老玩家', 1, '带着历史成绩，练过一周'),
          ('综合练习', 13, '第一章刚结束，有月报和衣橱'), ('回归', 27, '停了四个月再回来'),
          ('低频', 52, '每周练一次，正好一周年'))
# Starting points beyond the buttons of the home page.
PLACES = ('makina', 'makina 更多', '帮助', 'makina 适用目标', 'makina 聊聊', 'makina 清单', 'makina 回信', 'makina 月报',
          'makina 个人回忆', 'makina 羁绊', 'makina 故事', 'makina 商店 装扮', 'makina 衣橱', 'makina 季度', 'makina 周年',
          'makina 成长对照', 'makina 周计划', 'makina 回忆', 'makina 成就', 'makina 履历')
LIMIT = 220


async def prepare(root, name, weeks):
    life = Life(root, PLAYERS[name])
    for index in range(weeks):
        await life.week(index)
    life.now = max(life.now + 60, START + weeks * WEEK + 9 * 3600)
    return life


async def practise(life):
    """One session: take the current sheet, play a few of its charts and publish the scores."""
    songs = life.choices()
    for song in songs:
        life.now += 240
        life.play(song)
    life.now += 60
    life.publish(life.now - 5)
    return songs


async def walk(life, limit=LIMIT, seen=None):
    """Follow every button. Reading comes first, then each action once, in the order it was found."""
    pages, look, act = {}, list(PLACES), []
    while (look or act) and len(pages) < limit:
        command = (look or act).pop(0)
        if command in pages or command == '帮助':
            continue
        parsed = parse(command)
        if parsed is None:
            pages[command] = None      # belongs to another feature, such as 推荐歌曲
            continue
        if parsed.verb not in ('view', 'quote') and look and command not in PLACES:
            act.append(command)
            continue
        reply = await life.say(command)
        pages[command] = reply
        if reply is None:
            continue
        if seen:
            seen(command, reply)
        for _, action in reply.controls:
            if action not in pages:
                target = parse(action)
                (look if target is None or target.verb in ('view', 'quote') else act).append(action)
    return pages


def write_review(directory, scenes, width=640):
    """One self-contained folder: pictures, texts and a page that follows the same buttons."""
    font = available_font('/unused')
    data = []
    for name, weeks, note, pages in scenes:
        entries = {}
        for number, (command, reply) in enumerate(pages.items(), 1):
            if reply is None:
                continue
            file = ''
            if reply.card:
                from PIL import Image
                file = f'{name}-{number:03}.webp'
                with Image.open(render_text_image(reply, font)) as image:
                    if image.height > 4000:
                        print(f'  过长 {name} {command} {image.height}px', flush=True)
                    image = image.convert('RGB')
                    image.resize((width, round(image.height * width / image.width)), Image.LANCZOS).save(
                        directory / file, quality=72)
            entries[command] = dict(image=file, text=reply.text, buttons=reply.controls,
                                    act=parse(command).verb not in ('view', 'quote'))
        data.append(dict(name=name, weeks=weeks, note=note, pages=entries))
    template = Path(__file__).with_name('review_r2b.html').read_text(encoding='utf-8')
    (directory / 'index.html').write_text(
        template.replace('/*DATA*/null', json.dumps(data, ensure_ascii=False).replace('</', '<\\/')), encoding='utf-8')


async def review(scenes, width):
    directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'review'
    directory.mkdir()
    done = []
    for name, weeks, note in scenes:
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            life = await prepare(root, name, weeks)
            pages = await walk(life)
            missing = [command for command, reply in pages.items() if reply is None]
            print(f'{name} {weeks} 周：{len(pages)} 个命令，其他功能 {missing}', flush=True)
            done.append((name, weeks, note, pages))
    write_review(directory, done, width)


async def play(name, weeks):
    directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'play-r2b'
    directory.mkdir()
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        print(f'正在准备合成账号「{name}」，先过 {weeks} 周……', flush=True)
        life = await prepare(root, name, weeks)
        print('可以开始了。输入「makina」打开主页，也可以直接输入任何 makina 命令。', flush=True)
        print('@推荐 送一批新目标　@练习 打一轮并同步　@明天　@下周　@退出', flush=True)
        for number, line in enumerate(sys.stdin, 1):
            line = line.strip()
            if line == '@退出':
                return
            if line == '@推荐':
                life.sheet()
                print('新的推荐已送达。', flush=True)
            elif line == '@练习':
                print('练了 ' + '、'.join(f'合成曲 {song}' for song in await practise(life)) + '。发「makina 结算」看结果。', flush=True)
            elif line in ('@明天', '@下周'):
                life.now += DAY if line == '@明天' else WEEK
                print('时间往前走了。', flush=True)
            elif line:
                reply = await life.say(line) if parse(line) else None
                if reply is None:
                    print(HELP, flush=True)
                    continue
                print(reply.text + '\n' + '　'.join(f'[{label}] {action}' for label, action in reply.controls), flush=True)
                if reply.card:
                    file = directory / f'{number:03}.png'
                    file.write_bytes(render_text_image(reply, available_font('/unused')).getvalue())
                    print(f'图片 {file}', flush=True)


async def main():
    options = argparse.ArgumentParser()
    options.add_argument('--play', metavar='账号:周数')
    options.add_argument('--review', action='store_true')
    options.add_argument('--width', type=int, default=640, help='离线页面的图片宽度')
    options.add_argument('--only', default='', help='逗号分隔的账号名')
    args = options.parse_args()
    if args.play:
        name, _, weeks = args.play.partition(':')
        await play(name, int(weeks or 0))
    else:
        only = args.only.split(',') if args.only else [scene[0] for scene in SCENES]
        await review([scene for scene in SCENES if scene[0] in only], args.width)


if __name__ == '__main__':
    asyncio.run(main())
