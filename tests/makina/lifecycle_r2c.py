"""Real synthetic Publications, recommendations, purchases and visits for R2 round three.

Use -I -B and empty QA_RUN_TMPDIR + QA_EVIDENCE_DIR under /tmp. No direct writes to
business tables. The temporary terminal ledger is only for the independent audit.
"""
import argparse
import asyncio
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'),
                str(Path(__file__).resolve().parent), str(ROOT / 'scripts/makina')]

import lifecycle_r2b as previous
from experience import iso
from lifecycle_r2b import Habit, Life, WEEK
from simulate_wardrobe import OLD, PRICED, choose
from taiko_bot.makina import bond_catalog, collection, views, wardrobe_catalog
from taiko_bot.makina.release_calendar import ANCHOR

PLAYERS = {**previous.PLAYERS, **{p.name: p for p in (
    Habit('纯自主', 890000, 80, (1, 3, 6), 7),
    Habit('自主为主', 910000, 60, (2, 5), 5),
    Habit('同谱专练', 910000, 50, (1, 3, 5), 1),
    Habit('长期无PB', 890000, 100, (1, 4), 5),
    Habit('全连全良老玩家', 965000, 150, (2, 4), 4),
    Habit('几十条成绩', 830000, 28, (5,), 3),
    Habit('满级藏家', 965000, 140, (1, 4), 9),
    Habit('周末集中', 900000, 100, (5, 6), 9),
)}}
EXTENDED = ('纯自主', '低频', '同谱专练', '高频', '长期无PB')
SELF_ONLY = {'纯自主', '同谱专练', '长期无PB', '全连全良老玩家', '几十条成绩', '周末集中'}
STYLES = dict.fromkeys(PLAYERS, 'cheap')
STYLES.update(dict.fromkeys(('老玩家', '高频', '自主为主', '回归', '周末集中'), 'theme'))
STYLES.update(dict.fromkeys(('高水平', '单一方向', '全连全良老玩家', '长期卡关', '延迟同步'), 'outfit'))
GOODS = {part.id: part for part in (*OLD, *PRICED)}


def isolated():
    if not sys.flags.isolated or not __debug__:
        raise RuntimeError('use python -I -B without -O')
    roots = tuple(Path(os.environ[var]).resolve(strict=True) for var in ('QA_RUN_TMPDIR', 'QA_EVIDENCE_DIR'))
    if roots[0] == roots[1] or any(Path('/tmp') not in path.parents for path in roots):
        raise RuntimeError('use two separate temporary directories under /tmp')
    if os.environ.get('TAIKO_DA2_RUN_ID') is not None:
        raise RuntimeError('only local synthetic SQLite fixtures are supported')
    writable = tuple(f'{path}/' for path in roots)
    readable = (*writable, f'{ROOT}/', f'{sys.prefix}/', f'{sys.base_prefix}/',
                '/usr/share/zoneinfo/', '/usr/share/fonts/')

    def check(event, args):
        if event.startswith(('socket.connect', 'socket.getaddrinfo', 'subprocess.', 'os.system')):
            raise RuntimeError(event)
        if event == 'sqlite3.connect' and str(args[0]) != ':memory:':
            path = Path(unquote(urlsplit(str(args[0])).path))
            if not path.is_absolute() or '..' in path.parts or not any(p in path.parents for p in roots):
                raise RuntimeError('non-fixture database')
        if event == 'open' and isinstance(args[0], (bytes, str)):
            name = os.path.abspath(os.fsdecode(args[0]))
            writing = args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)
            if not name.startswith(writable if writing else readable):
                raise RuntimeError('non-fixture file access')

    sys.addaudithook(check)
    return roots


class CandidateLife(Life):
    def __init__(self, root, habit):
        self.initial, self.offset, self.index = True, 0, 0
        self.preparing = habit.name == '满级藏家'
        self.charts, self.stages, self.sheets = {}, 0, 0
        self.timeline, self.checkpoints = [], {}
        self.style = STYLES[habit.name]
        super().__init__(root, habit)
        self.original = dict(rows=len(self.rows), played=sum(bool(r['stage_cnt']) for r in self.rows),
                             fc=sum(bool(r['full_combo_cnt']) for r in self.rows),
                             perfect=sum(bool(r['dondaful_combo_cnt']) for r in self.rows))

    def publish(self, sync_at):
        if self.initial:
            self.initial = False
            if self.habit.name == '几十条成绩':
                self.rows = self.rows[:34]
            if self.habit.name == '全连全良老玩家':
                for row in self.rows[:130]:
                    row.update(full_combo_cnt=1, crown='gold')
                    if row['song_no'] <= 50:
                        row.update(high_score=1_000_000, best_score_rank=8, dondaful_combo_cnt=1, crown='rainbow')
        super().publish(sync_at)

    def card(self, kind, row):
        song = row['song_no']
        result = super().card(kind, row)
        if result and kind in ('pb', 'flag', 'crown'):
            room = self.ceiling[song] - (result['target'] or 900000)
            readiness = 'ready_now' if room >= 8000 else 'reasonable_stretch' if room >= 0 else 'out_of_reach'
            result['evidence'] = dict(b4=dict(actionability=dict(readiness=readiness)),
                                      details=dict(b4ValidUntil=iso(self.now + WEEK)))
        return result

    def play(self, song):
        self.stages += 1
        self.charts.setdefault(self.index, set()).add(song)
        row = self.rows[song - 1]
        if self.habit.name == '长期无PB':
            row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                       update_datetime=iso(self.now - 20))
        else:
            super().play(song)

    def sheet(self):
        if self.habit.name in SELF_ONLY or self.habit.name == '满级藏家' and not self.preparing:
            return
        if self.habit.name == '自主为主' and self.index % 4:
            return
        super().sheet()
        self.sheets += 1

    def choices(self):
        if self.habit.name == '同谱专练':
            return [1]
        if self.habit.name in SELF_ONLY | {'自主为主', '满级藏家'} and not self.preparing:
            pool = len(self.rows) if self.habit.name != '长期无PB' else self.habit.known
            songs = self.random.sample(range(1, pool + 1), self.habit.charts)
            if self.habit.name == '自主为主' and self.index % 4 == 0:
                picked = super().choices()[0]
                if picked not in songs:
                    songs[0] = picked
            return songs
        return super().choices()

    async def say(self, text):
        reply = await super().say(text)
        assert reply is not None, (self.index, text)
        return reply

    async def spend(self):
        with self.engine.ledger.snapshot() as conn:
            inventory, _ = collection.holdings(conn, self.fx.player)
            # The application recomputes from the reward ledger on every trade.
            earned = conn.execute('SELECT sand FROM profile').fetchone()[0]
            balance = collection.available_sand(conn, self.fx.player, earned=earned)
        while (item := choose(self.style, self.index, inventory)) and balance >= item.price:
            assert wardrobe_catalog.started(item, self.now)
            for verb in ('商品', '兑换', '装备'):
                await self.say(f'makina {verb} {item.number}')
            with self.engine.ledger.snapshot() as conn:
                inventory, title = collection.holdings(conn, self.fx.player)
                assert collection.available_sand(conn, self.fx.player) == balance - item.price
                assert item.id in inventory
                if getattr(item, 'kind', 'title') == 'title':
                    assert title == item.id
                else:
                    assert conn.execute('SELECT item_id FROM equipped_item WHERE slot=?',
                                        (item.kind,)).fetchone()[0] == item.id
            balance -= item.price
            self.bought += 1

    def snapshot(self, detail=False):
        with self.engine.ledger.snapshot() as conn:
            profile = views.profile_view(conn, self.fx.player, self.engine.rules)
            inventory, _ = collection.holdings(conn, self.fx.player)
            spent = conn.execute('SELECT COALESCE(SUM(price),0) FROM purchase').fetchone()[0]
            line = {key: profile[key] for key in ('level', 'exp', 'sand', 'bond', 'bond_level', 'nickname')}
            line.update(spent=spent, bought=self.bought,
                        gifts=sum(item.id in inventory for item in wardrobe_catalog.GIFTS),
                        sheets=self.sheets, stages=self.stages, db_bytes=self.path.stat().st_size)
            assert line['sand'] >= spent and self.bought == len(set(inventory).intersection(GOODS))
            if detail:
                line['tables'] = {name: conn.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
                                  for name in ('practice_target', 'practice_event', 'reward', 'personal_memory',
                                               'achievement_unlock', 'growth_memory', 'inventory_entitlement')}
                line['reviews'] = dict(conn.execute('SELECT kind,COUNT(*) FROM makina_review GROUP BY kind'))
                line['reactions'] = len(self.reactions)
                line['distinct_reactions'] = len({phrase for _, phrase in self.reactions})
                line['commands'] = dict(self.commands)
                line['bond_name'] = profile['bond_name']
            return line

    async def week(self, index):
        self.index = index
        await super().week(index)
        line = self.snapshot()
        if index in self.charts:
            if line['bond_level'] >= bond_catalog.NICKNAME_LEVEL and not line['nickname']:
                await self.say('makina 称呼 小夏')
                line = self.snapshot()
                assert line['nickname'] == '小夏'
            if index % 12 == 2:
                await self.say('makina 自主练习')
                await self.say('makina 故事')
            if index and index % 52 == 1:
                await self.say('makina 周年')
        line.update(distinct=len(self.charts.get(index, ())), at=self.now)
        self.timeline.append(line)

    async def settle_final(self, index):
        # End the last grace period, let the last year complete, and verify replay.
        self.now = ANCHOR + index * WEEK + max(6 * previous.DAY, (self.engine.rules['cycle']['grace_hours'] + 1) * 3600)
        for page in ('结算', '回信', '月报', '季度', '周年'):
            await self.say('makina ' + page)
        before = self.snapshot(True)
        await self.say('makina 结算')
        after = self.snapshot(True)
        for key in ('exp', 'sand', 'bond', 'bought', 'spent', 'tables', 'reviews'):
            assert before[key] == after[key], (self.habit.name, key, before[key], after[key])
        return after


async def run(name, weeks, scratch, output):
    habit = PLAYERS[name]
    began = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=scratch) as root:
        life = CandidateLife(root, habit)
        if life.preparing:
            while life.offset < 260:
                await life.week(life.offset)
                life.offset += 1
                state = life.timeline[-1]
                if life.offset % 26 == 0:
                    print(name, 'warmup', life.offset, state['bought'],
                          round(time.perf_counter() - began, 2), flush=True)
                if state['level'] == 30 and state['bond_level'] == 10 and state['bought'] >= len(GOODS) - 2:
                    break
            else:
                raise AssertionError('collector did not reach the assumed initial state')
            life.preparing = False
            life.checkpoints[0] = life.snapshot(True)
            life.habit = replace(habit, sessions=(5,), charts=3)
        for week in range(1, weeks + 1):
            await life.week(life.offset + week - 1)
            if week % 26 == 0 or week == weeks:
                life.checkpoints[week] = life.snapshot(True)
                print(name, week, life.checkpoints[week]['tables']['practice_event'],
                      round(time.perf_counter() - began, 2), flush=True)
        final = await life.settle_final(life.offset + weeks)
        record = dict(name=name, weeks=weeks, offset=life.offset, original=life.original,
                      habit=asdict(life.habit), style=life.style, timeline=life.timeline, checkpoints=life.checkpoints,
                      final=final, elapsed=round(time.perf_counter() - began, 2),
                      active_seconds=round(sum(life.elapsed), 2))
        with sqlite3.connect(life.path) as source, sqlite3.connect(output / (name + '.sqlite3')) as sink:
            source.backup(sink)
        (output / (name + '.json')).write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--players', default=','.join(PLAYERS))
    parser.add_argument('--weeks', type=int, help='override 156 weeks and the five extended 260-week runs')
    args = parser.parse_args()
    if args.weeks is not None and args.weeks < 1:
        parser.error('weeks must be positive')
    scratch, output = isolated()
    for name in args.players.split(','):
        await run(name, args.weeks or (260 if name in EXTENDED else 156), scratch, output)


if __name__ == '__main__':
    asyncio.run(main())
