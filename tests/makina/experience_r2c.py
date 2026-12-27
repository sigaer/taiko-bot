"""Build the offline review under QA_EVIDENCE_DIR or replay live synthetic commands.

    python3.11 -I -B tests/makina/experience_r2c.py --review
    python3.11 -I -B tests/makina/experience_r2c.py --play 综合练习

No network, live account, service or writable shared asset directory is needed.
"""
import argparse
import asyncio
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'), str(Path(__file__).resolve().parent)]

from experience_r2c_capture import Capture, Pictures, export
from experience_r2c_routes import ACTORS
from experience_r2c_world import WEEK, prepare
from taiko_bot.makina.qq import parse


def _isolated(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
        raise RuntimeError(f'离线练习室禁止 {event}')


def _actor(name):
    for actor in ACTORS:
        if name in (actor.slug, actor.name):
            return actor
    raise ValueError('请选择「' + '、'.join(a.name for a in ACTORS) + '」中的一个账号')


async def review(directory, actors, channel, audit=False):
    pictures, scenes = Pictures(directory / 'images'), []
    for actor in actors:
        print(f'准备 {actor.name}…', flush=True)
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            room = await prepare(root, actor)
            if channel:
                from experience_buttons import Channel
                room.channel = Channel(channel)
            scene = await Capture(room, actor, (lambda *a: {}) if audit else pictures).walk()
            print(f"{actor.name} · {scene['steps']} 步 · {len(scene['pages'])} 条回复", flush=True)
            scenes.append(scene)
    if audit:
        import json
        (directory / 'audit.json').write_text(json.dumps(scenes, ensure_ascii=False), encoding='utf-8')
        return
    index = export(scenes, directory)
    print(f"{sum(s['steps'] for s in scenes)} 步 · {sum(len(s['pages']) for s in scenes)} 条回复 · "
          f"{len(pictures.drawn)} 张不同画面")
    print(index)


async def play(directory, actor):
    pictures = Pictures(directory / 'images')
    print(f'准备合成账号「{actor.name}」…', flush=True)
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        room = await prepare(root, actor)
        print(f'{room.stamp}  {actor.note}')
        print('可输入任意 makina 指令和 @练习 曲号 [分数]、@曲目、@推荐、@下周、@退出。', flush=True)
        for line in sys.stdin:
            line = line.strip()
            if line == '@退出':
                return
            if line == '@下周':
                room.now += WEEK
                print(room.stamp, flush=True)
            elif line == '@推荐':
                room.sheet()
                print('合成推荐已送达。发「makina 适用目标」查看。', flush=True)
            elif line == '@曲目':
                print('\n'.join(f"{item['id']}  {item['song_name']}" for item in room.catalog), flush=True)
            elif line.startswith('@练习 '):
                try:
                    args = line.split()
                    number = int(args[1])
                    score = int(args[2]) if len(args) == 3 else 0
                    if not 1 <= number <= len(room.rows) or len(args) > 3 or not 0 <= score <= 1_000_000:
                        raise ValueError
                except (ValueError, IndexError):
                    print('例如「@练习 13 845000」。发「@曲目」看编号。', flush=True)
                    continue
                room.play((number,), score)
                print('合成成绩已更新。发「makina 结算」查看。', flush=True)
            elif parse(line) and parse(line).page_name != '用法':
                reply = await room.say(line)
                print(reply.text)
                print('　'.join(f'[{label}] {action}' for label, action in reply.controls))
                image = pictures(reply, line)
                if image:
                    print(directory / image['image'])
                sys.stdout.flush()
            else:
                print('这里仅重放 Makina 指令。发「makina 帮助」查看。', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--review', action='store_true')
    options.add_argument('--play', metavar='账号')
    parser.add_argument('--only', metavar='账号,账号', default='', help='只生成列出的账号')
    parser.add_argument('--channel', choices=('group', 'c2c', 'onebot'), default='group')
    parser.add_argument('--audit', action='store_true')
    args = parser.parse_args()
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        parser.error('请在隔离 SQLite 环境运行')
    sys.addaudithook(_isolated)
    Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)
    out = Path(os.environ['QA_EVIDENCE_DIR']).resolve(strict=True) / ('play-r2c' if args.play else 'review-r2c')
    if out.exists():
        out = Path(tempfile.mkdtemp(dir=out.parent, prefix=out.name + '-'))
    else:
        out.mkdir()
    if args.play:
        asyncio.run(play(out, _actor(args.play)))
    else:
        actors = tuple(_actor(n.strip()) for n in args.only.split(',')) if args.only else ACTORS
        asyncio.run(review(out, actors, args.channel, args.audit))


if __name__ == '__main__':
    main()
