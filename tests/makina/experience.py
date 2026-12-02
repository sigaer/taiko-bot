"""Playable, disposable QA world. Only construct synthetic data below a temporary root."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from test_native import NativeFixture, action
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.service import handle_text


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


class World:
    def __init__(self, path, *, source='wahlap', veteran=False, empty=False):
        self.fx = NativeFixture(path, source=source)
        self.path = self.fx.root / 'makina' / 'growth.sqlite3'
        self.engine = GrowthEngine(self.path)
        self.now = int(datetime.fromisoformat('2026-12-01T10:00:00+08:00').timestamp())
        self.rows = []
        for i in range(1, 23 if not empty else 1):
            played = i <= 18 or veteran
            self.rows.append(dict(song_no=i, level=4, high_score=820000 if played else 0,
                                  stage_cnt=8 if played else 0, best_score_rank=4 if played else 0,
                                  clear_cnt=int(played), full_combo_cnt=int(veteran),
                                  dondaful_combo_cnt=int(veteran), crown='dondaful' if veteran else 'silver',
                                  update_datetime=iso(self.now - 200)))
        self.publish(self.now - 60)
        if not empty:
            self.fx.offer(self.pool(veteran))

    @staticmethod
    def pool(veteran=False):
        pb = dict(action(2), goal='稳定达到 900,000 分')
        flag = dict(action(4), module='flag', kind='flag_jinya', goal='取得金雅', target=950000,
                    lifecycle=dict(field='best_score_rank', threshold=5))
        specialist = dict(action(6), module='specialist', kind='train_complex', goal='练习复合 · 进阶',
                          target=None, lifecycle={}, evidence=dict(details=dict(fit=dict(stage='进阶'))))
        crown = dict(action(8), module='crown', kind='full_combo', goal='取得全连 FC', target=None,
                     lifecycle=dict(field='full_combo_cnt', threshold=1))
        return [pb, flag, specialist] + ([] if veteran else [crown])

    def publish(self, sync_at):
        rows = deepcopy(self.rows)
        proofs = {}
        if self.fx.source == 'hiroba':
            for row in rows:
                row.update(_hiroba_crown=row['crown'], _hiroba_badge={4: 'silver', 5: 'gold'}.get(row['best_score_rank']),
                           update_datetime=iso(sync_at - 2))
                proofs[f"song:{row['song_no']}:course:{row['level']}"] = dict(started_at=iso(sync_at - 10),
                    required_counters=['stage_cnt','high_score','best_score_rank','clear_cnt',
                                       'full_combo_cnt','dondaful_combo_cnt'])
        manifest = self.fx.publish(dict(songs=rows, _meta=dict(source=self.fx.source,
                        source_account=self.fx.player, merge_topology=[], synced_at=iso(sync_at))))
        if proofs:
            from taiko_bot.makina.hiroba_receipts import write_proofs
            write_proofs(self.path.parent, self.fx.player, manifest, rows, proofs)

    def play(self, *, play_at=None):
        self.now += 120
        for row in self.rows:
            row.update(stage_cnt=row['stage_cnt'] + 1, high_score=970000, best_score_rank=5,
                       clear_cnt=row['clear_cnt'] + 1, full_combo_cnt=row['full_combo_cnt'] + 1,
                       crown='gold', update_datetime=iso(play_at if play_at is not None else self.now - 20))
        self.publish(self.now - 5)

    async def command(self, text, send=None):
        messages = []
        async def receive(reply, verify, *, controls=()):
            if verify:
                verify()
            messages.append(reply)
        await handle_text(self.fx.actor, text, self.fx.reader, self.engine, send or receive,
                          clock=lambda: self.now)
        return '\n'.join(messages)

    async def list_ids(self, page='任务'):
        numbers = []
        cursor = 1
        while True:
            text = await self.command(f'真希奈 {page} {cursor}')
            here = [int(n) for n in re.findall(r'^练习 (\d+) ', text, re.M)]
            if page == '任务':
                return here
            if not here:
                return numbers
            numbers.extend(here)
            cursor += 1


def typed_commands():
    print('合成练习室已打开。输入「我的Makina」开始，「@合成游玩」更新成绩，「@下周二」推进时间，「@退出」结束。', flush=True)
    for line in sys.stdin:
        text = line.strip()
        if text == '@退出':
            return
        if text:
            yield text


async def demo(commands):
    scratch = Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        world = World(root)
        for text in (typed_commands() if commands == ['--interactive'] else commands):
            print(f'\n> {text}')
            if text == '@接受全部':
                for mid in await world.list_ids():
                    print(await world.command(f'真希奈 接受 {mid}'))
            elif text == '@合成游玩':
                world.play()
                print('已写入新的合成 Publication。')
            elif text == '@下周二':
                world.now += 7 * 86400
                print('合成时钟已跨过宽限期。')
            else:
                print(await world.command(text))
            sys.stdout.flush()


if __name__ == '__main__':
    asyncio.run(demo(sys.argv[1:] or ['我的Makina', '真希奈 周计划', '真希奈 委托', '@接受全部',
                                      '@合成游玩', '真希奈 结算', '真希奈 奖励', '@下周二',
                                      '真希奈 结算', '真希奈 羁绊']))
