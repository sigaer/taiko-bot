"""An isolated, playable World using native grants, real settlement and the actual public replies."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'), str(Path(__file__).resolve().parent)]

from experience import World, iso
from taiko_bot.makina import goal_rewards
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.service import handle_text

DAY = 86400
DEFAULT = ['makina', 'makina 适用目标', '@合成普通达成', 'makina 结算',
           '@合成金合格', 'makina 结算', 'makina', 'makina 共同经历', 'makina 聊聊 休息']


class Room(World):
    """A challenge at 898,800 points. First reach 900,000, then 940,000 for gold."""
    def __init__(self, root, *, delivered=True, name='', spare=False, source='wahlap', score=898800,
                 sheet_at=None, **options):
        if os.getenv('TAIKO_DA2_RUN_ID') or not Path(root).resolve().is_relative_to(
                Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)):
            raise ValueError('requires an isolated virtual score store')
        super().__init__(root, delivered=False, spare=spare, source=source, **options)
        self.now = sheet_at if sheet_at is not None else goal_rewards.TABLES[0][0] + DAY + 10*3600
        if options.get('empty'):
            return
        if name:
            for leaf in ('song_data.json', 'song_data_raw.json'):
                path = self.fx.songs / leaf
                songs = json.loads(path.read_text())
                songs[9]['song_name'] = name
                path.write_text(json.dumps(songs, ensure_ascii=False))
        self.row(10)['high_score'] = score
        self.publish(self.now - 60)
        self.cards = self.pool(spare=spare)
        for card in self.cards:
            if card['module'] == 'pb':
                readiness = 'reasonable_stretch' if card['actionId'] == 'a10' else 'ready_now'
                card['evidence']['b4'] = dict(actionability=dict(readiness=readiness))
        self.fx.offer(self.cards)
        if delivered:
            self.deliver()

    def row(self, song):
        return next(row for row in self.rows if row['song_no'] == song)

    def practice(self, *songs, when=None, **changes):
        self.now += 120
        for song in songs:
            row = self.row(song)
            row['stage_cnt'] += 1
            row['clear_cnt'] += 1
            row.update(update_datetime=iso(when or self.now - 20), **changes)
        self.publish(self.now - 5)

    async def two_gold(self):
        # Go through the real, acknowledged handler. Never manufacture an award,
        # visit or "already seen" bit in order to set up the next scene.
        await self.command('makina')
        for song in (2, 16):
            self.practice(song, high_score=945000, best_score_rank=5)
            await self.command('makina 结算')

    async def reply(self, command, *, key=None, receive=None):
        replies = []
        async def send(reply, verify):
            if command in ('makina 更新并结算', 'makina 帮助'):
                assert verify is None and not reply.player
            else:
                verify()
            if receive:
                await receive(reply, verify)
            replies.append(reply)
        if not await handle_text(self.fx.actor, command, self.fx.reader, self.engine, None, send_rendered=send,
                                 request_key=key, clock=lambda: self.now):
            raise ValueError('仅接受 Makina 命令')
        return replies[0] if replies else None


def save(reply, directory, slug):
    directory.mkdir(parents=True, exist_ok=True)
    if reply.card:
        image = render_text_image(reply, available_font('/unused'))
        (directory / (slug + '.png')).write_bytes(image.getvalue())
    controls = '\n'.join(f'  {label} → {action}' for label, action in reply.controls)
    (directory / (slug + '.txt')).write_text(reply.text + '\n\n按钮\n' + controls + '\n', encoding='utf-8')


def interactive():
    print('已准备好两张金合格。输入「makina」开始。', flush=True)
    print('合成操作可用 @合成普通达成、@合成金合格、@下周、@退出。', flush=True)
    for line in sys.stdin:
        if line.strip() == '@退出':
            return
        if line.strip():
            yield line.strip()


async def main(commands):
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        w = Room(root)
        await w.two_gold()
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'play-r2'
        print('仅合成账号。练习指令模拟一次已同步的国服游玩，不写入奖励或回执。', flush=True)
        print(f'图片和文本保存到 {directory}', flush=True)
        for i, command in enumerate(interactive() if commands == ['--interactive'] else commands, 1):
            print('\n> ' + command)
            if command in ('@合成普通达成', '@合成金合格'):
                score = 940000 if command == '@合成金合格' else 900000
                w.practice(10, high_score=max(w.row(10)['high_score'], score))
                print('合成曲 10 已更新。发「makina 结算」看结果。')
            elif command == '@下周':
                w.now += 7*DAY
                print('已推进一周。')
            elif command.casefold().lstrip('/').startswith(('makina', '真希奈', '我的')):
                from taiko_bot.makina.qq import parse
                parsed = parse(command)
                if not parsed or parsed.page_name in ('帮助', '用法'):
                    from taiko_bot.makina.presentation.copy import HELP
                    print(HELP)
                else:
                    async def receive(reply, verify, slug=f'{i:02}'):
                        save(reply, directory, slug)
                        verify()
                    result = await w.reply(command, receive=receive)
                    print(result.text)
            else:
                print('这里仅运行隔离的 Makina 命令。游玩和同步请用 @合成金合格。')
            sys.stdout.flush()


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1:] or DEFAULT))
