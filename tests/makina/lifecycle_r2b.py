"""Ten synthetic players live through weeks or years of real publications, deliveries, settlements and commands.

Nothing is written into the ledger directly. A score only appears in the next synthetic publication, and every
number reported is read back afterwards. The practice habits are assumptions, so this checks pacing, fairness and
repetition. It says nothing about whether real players would stay.

    lifecycle_r2b.py --weeks 52 --players 新玩家,低频
"""
import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import random
import sqlite3
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'), str(Path(__file__).resolve().parent)]

from experience import World, iso
from sakura_taiko_core.score.scoreline import _score_target_map
from test_native import NativeFixture, action
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.qq import parse
from taiko_bot.makina.release_calendar import ANCHOR as START
from taiko_bot.makina.service import handle_text, sync_sheet_delivery
from taiko_bot.portfolio.flag import RANK_DISPLAY, next_flag

DAY, WEEK = 86400, 7*86400
SONGS = 160
# The fixture uses a one-million extreme line. 5 is gold, 6 is pink.
LINES = _score_target_map(1_000_000)
RANKS = tuple(enumerate(('goku', 'ziya', 'fenya', 'jinya', 'yincui', 'tongcui', 'baicui')))
KINDS = ('pb', 'flag', 'crown', 'complex', 'rhythm', 'speed', 'explore')


@dataclass(frozen=True)
class Habit:
    name: str
    skill: int             # where this player's charts settle, in points
    known: int             # charts with a score before meeting Makina
    sessions: tuple        # days of the week on which this player practises
    charts: int            # different charts per session
    kinds: tuple = KINDS
    learn: float = .35     # how much of the remaining distance one play closes
    away: tuple = ()       # [first, last) week without any practice or visit
    late: bool = False     # scores arrive one week later


PLAYERS = {p.name: p for p in (
    Habit('新玩家', 780000, 0, (1, 4), 3, ('pb', 'explore', 'crown'), .25),
    Habit('老玩家', 930000, 140, (2, 5), 4),
    Habit('低频', 880000, 60, (5,), 2),
    Habit('单一方向', 890000, 60, (1, 3, 5), 3, ('complex',)),
    Habit('综合练习', 910000, 90, (1, 3, 5), 5),
    Habit('高水平', 985000, 150, (2, 4, 6), 4, ('pb', 'crown', 'speed', 'complex')),
    Habit('高频', 930000, 120, (0, 1, 2, 4, 5, 6), 6),
    Habit('长期卡关', 896500, 40, (2, 5), 2, ('pb',), .3),
    Habit('回归', 900000, 80, (2, 5), 4, away=(10, 26)),
    Habit('延迟同步', 900000, 80, (2, 5), 4, late=True),
)}


class Life(World):
    def __init__(self, root, habit, seed=7):
        self.habit, self.random = habit, random.Random(f'{habit.name}/{seed}')
        self.fx = NativeFixture(root)
        self.path = self.fx.root / 'makina' / 'growth.sqlite3'
        self.engine = GrowthEngine(self.path)
        for leaf in ('song_data.json', 'song_data_raw.json'):
            (self.fx.songs / leaf).write_text(json.dumps(
                [dict(id=i, song_name=f'合成曲 {i}', shelf_status=0, level_4=4 + i % 7) for i in range(1, SONGS + 1)]))
        self.now = START + 9*3600
        self.ceiling = {i: min(999000, round(habit.skill + self.random.gauss(0, 32000))) for i in range(1, SONGS + 1)}
        self.rows, self.pending = [], []
        for i in range(1, SONGS + 1):
            played = i <= habit.known
            best = round(self.ceiling[i] * self.random.uniform(.88, .985)) if played else 0
            self.rows.append(dict(song_no=i, level=4, high_score=best, stage_cnt=8 if played else 0, clear_cnt=int(played),
                                  best_score_rank=self.rank(best), full_combo_cnt=0, dondaful_combo_cnt=0,
                                  crown='silver' if played else 'none', update_datetime=iso(self.now - 40*DAY)))
        if habit.name == '长期卡关':
            # Always a little better, never past the next threshold.
            self.ceiling = {r['song_no']: (r['high_score'] // 10000 + 1)*10000 - 500 for r in self.rows}
        self.publish(self.now - 60)
        self.left, self.bought = None, 0
        self.commands, self.reactions, self.next_steps, self.elapsed = Counter(), [], [], []

    @staticmethod
    def rank(score):
        return next((8 - index for index, key in RANKS if score >= LINES[key]), int(bool(score)))

    def pool(self):
        """A plausible sheet: the next threshold of played charts, badges, crowns, directions and unplayed charts."""
        rows = [r for r in self.rows if r['high_score']]
        self.random.shuffle(rows)
        cards = []
        for kind in KINDS:
            source = [r for r in self.rows if not r['high_score']][:2] if kind == 'explore' else rows[:]
            for row in source[:40]:
                card = self.card(kind, row)
                if card and all(c['family'] != card['family'] for c in cards):
                    cards.append(card)
                    if sum(c['qaKind'] == kind for c in cards) == (3 if kind == 'pb' else 1):
                        break
        return [{k: v for k, v in card.items() if k != 'qaKind'} for card in cards]

    def card(self, kind, row):
        song, best = row['song_no'], row['high_score']
        base = dict(action(song), stars=4 + song % 7, qaKind=kind)
        room = self.ceiling[song] - best
        base['evidence']['b4'] = dict(actionability=dict(
            readiness='ready_now' if room > 8000 else 'reasonable_stretch' if room > 0 else 'out_of_reach'))
        if kind == 'pb':
            target = (best // 10000 + 1) * 10000
            return target < 1000000 and dict(base, goal=f'稳定达到 {target:,} 分', target=target,
                                             lifecycle=dict(field='high_score', threshold=target))
        if kind == 'flag':
            candidate = next_flag(row)
            if not candidate:
                return None
            rank, key = candidate
            return dict(base, module='flag', kind='flag_' + key, goal='取得' + RANK_DISPLAY[rank], target=LINES[key],
                        lifecycle=dict(field='best_score_rank', threshold=rank))
        if kind == 'crown':
            return not row['full_combo_cnt'] and dict(base, module='crown', kind='full_combo', goal='取得全连 FC',
                                                      target=None, lifecycle=dict(field='full_combo_cnt', threshold=1))
        if kind == 'explore':
            return dict(base, module='specialist', kind='explore_chart', goal='练习基础节奏', target=None, lifecycle={},
                        evidence=dict(details=dict(fit=dict(stage=None))))
        stage = self.random.choice(('巩固', '进阶', '挑战'))
        label = {'complex': '复合', 'rhythm': '节奏', 'speed': '体力'}[kind]
        return dict(base, module='specialist', kind=f'train_{kind}', goal=f'练习{label} · {stage}', target=None,
                    lifecycle={}, evidence=dict(details=dict(fit=dict(stage=stage))))

    def sheet(self):
        pool = self.pool()
        if pool:
            self.fx.offer(pool)
            self.deliver()
            # The real 推荐歌曲 registers its goals right after the acknowledged delivery.
            sync_sheet_delivery(self.fx.reader, self.fx.actor, self.fx.player, self.engine, self.now)

    def play(self, song):
        row = self.rows[song - 1]
        best, top = row['high_score'], self.ceiling[song]
        score = best + (top - best) * self.random.uniform(.2, 1.6) * self.habit.learn if best else top * .86
        score = min(1000000, max(best, round(score + self.random.gauss(0, 1500))) // 10 * 10)
        if self.habit.name == '长期卡关':
            score = min(score, top)
        combo = self.random.random() < max(0, (score - 850000) / 900000)
        # A rounded attempt can fall short. The lifetime best cannot move backwards.
        best = max(best, score)
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=best, best_score_rank=self.rank(best),
                   clear_cnt=row['clear_cnt'] + int(score > 600000), full_combo_cnt=row['full_combo_cnt'] + int(combo),
                   update_datetime=iso(self.now - 20))
        row['crown'] = 'gold' if row['full_combo_cnt'] else 'silver' if row['clear_cnt'] else 'none'
        if row['dondaful_combo_cnt']:
            row['crown'] = 'rainbow'

    def choices(self):
        """Prefer goals this habit cares about. Nobody plays only what the bot says, so one chart is free."""
        with sqlite3.connect(self.path) as db:
            held = [json.loads(s) for s, in db.execute(
                "SELECT spec FROM practice_target WHERE status IN ('offered','accepted') ORDER BY id DESC LIMIT 60")]
        wanted = []
        for spec in held:
            act = spec.get('action', spec)
            kind = {'pb': 'pb', 'flag': 'flag', 'crown': 'crown'}.get(act['module'], act['kind'].rsplit('_', 1)[-1])
            if (kind if kind != 'chart' else 'explore') in self.habit.kinds:
                wanted.append(int(spec['chart'].split(':')[1]))
        wanted = list(dict.fromkeys(wanted))[:self.habit.charts * 3]
        self.random.shuffle(wanted)
        if self.habit.name == '长期卡关':
            # Without a goal to chase, the same two familiar charts again.
            return (sorted(wanted) or [1, 2])[:self.habit.charts]
        free = self.random.randint(1, max(1, self.habit.known or 6))
        return list(dict.fromkeys([*wanted[:self.habit.charts - 1], free]))

    async def say(self, text):
        parsed = parse(text)
        if parsed is None or parsed.page_name == '用法':
            self.commands['未接通 ' + text.split()[1]] += 1
            return None
        replies, begun = [], time.perf_counter()

        async def send(reply, verify):
            if text in ('makina 更新并结算', 'makina 帮助'):
                assert verify is None and not reply.player
            else:
                verify()
            replies.append(reply)
        self.now += 30
        await handle_text(self.fx.actor, text, self.fx.reader, self.engine, None, send_rendered=send,
                          clock=lambda: self.now)
        self.elapsed.append(time.perf_counter() - begun)
        self.commands[text.split()[1] if ' ' in text else '主页'] += 1
        reply = replies[0]
        info = getattr(reply.screen, 'companion', None)
        if info and info.reaction:
            self.reactions.append((self.now, info.reaction))
        return reply

    async def spend(self):
        """Save for the cheapest visible item, confirm the quoted price, then wear it."""
        from taiko_bot.makina import collection, collection_catalog, wardrobe_catalog
        with self.engine.ledger.snapshot() as conn:
            sand = collection.available_sand(conn, self.fx.player)
            goods = (*collection_catalog.BY_NUMBER.values(), *wardrobe_catalog.ITEMS)
            open_goods = [g for g in goods if g.price and wardrobe_catalog.started(g, self.now)
                          and not collection.owned(conn, self.fx.player, g)]
        self.left = len(open_goods)
        # Every fourth purchase waits for something dearer, like a player with a goal.
        wish = sorted(open_goods, key=lambda g: (g.price, g.number))
        wish = wish[len(wish) // 2 if self.bought % 4 == 3 else 0:]
        item = wish[0].number if wish and wish[0].price <= sand else None
        if item:
            for verb in ('商品', '兑换', '装备'):
                await self.say(f'makina {verb} {item}')
            self.bought += 1

    async def week(self, index):
        monday = START + index*WEEK
        habit = self.habit
        if habit.away and habit.away[0] <= index < habit.away[1]:
            return
        first = True
        for day in habit.sessions:
            self.now = monday + day*DAY + 18*3600 + self.random.randint(0, 9000)
            if first:
                await self.say('makina')
                self.sheet()
            for song in self.choices():
                self.now += 240
                self.play(song)
            self.now += 300
            if not habit.late:
                self.publish(self.now - 5)
                await self.say('makina 结算')
                await self.say('makina')
            if first:
                await self.say('makina 回信')
                await self.say('makina 清单')
                if index % 4 == 1:
                    await self.say('makina 月报')
                    await self.say('makina 个人回忆')
                if index % 12 == 1 and index > 1:
                    await self.say('makina 季度')
                    await self.say('makina 成长对照')
                if index % 52 == 0 and index:
                    await self.say('makina 周年')
            first = False
        await self.spend()
        if habit.late:
            # Friday's plays reach the publication after the next week has begun.
            self.now = monday + WEEK + 12*3600
            self.publish(self.now - 5)
            await self.say('makina 结算')

    def totals(self):
        with sqlite3.connect(self.path) as db:
            one = lambda sql: (db.execute(sql).fetchone() or (0,))[0] or 0
            spent = one("SELECT SUM(price) FROM purchase")
            profile = db.execute('SELECT exp,sand,bond FROM profile').fetchone() or (0, 0, 0)
            return dict(unowned=self.left, exp=profile[0], earned=profile[1], bond=profile[2], spent=spent, balance=profile[1] - spent,
                        purchases=one('SELECT COUNT(*) FROM purchase'),
                        items=one('SELECT COUNT(*) FROM inventory_entitlement'),
                        memories=one('SELECT COUNT(*) FROM personal_memory'),
                        letters=one("SELECT COUNT(*) FROM makina_review WHERE kind='week'"),
                        reviews=one("SELECT COUNT(*) FROM makina_review WHERE kind<>'week'"),
                        achieved=one("SELECT COUNT(*) FROM practice_target WHERE status='completed'"),
                        targets=one('SELECT COUNT(*) FROM practice_target'))


async def live(name, weeks, root):
    life, history, begun = Life(root, PLAYERS[name]), [], time.monotonic()
    for index in range(weeks):
        await life.week(index)
        history.append(life.totals())
    last, gaps = {}, []
    for position, (_, text) in enumerate(life.reactions):
        if text in last:
            gaps.append(position - last[text])
        last[text] = position
    timings = sorted(life.elapsed)
    marks = {str(w): history[w - 1] for w in (1, 4, 12, 26, 52, 78, 104, 156) if w <= weeks}
    return dict(player=name, weeks=weeks, marks=marks, final=history[-1], weekly=history,
                first_purchase=next((i + 1 for i, h in enumerate(history) if h['purchases']), None),
                commands=dict(life.commands), reactions=dict(shown=len(life.reactions), distinct=len(last),
                    nearest_repeat=min(gaps, default=None)),
                milliseconds=dict(first=round(1000*sum(life.elapsed[:20])/20, 1), last=round(1000*sum(life.elapsed[-20:])/20, 1),
                                  p95=round(1000*timings[int(len(timings)*.95)], 1)),
                seconds=round(time.monotonic() - begun, 1))


async def main():
    options = argparse.ArgumentParser()
    options.add_argument('--weeks', type=int, default=12)
    options.add_argument('--players', default=','.join(PLAYERS))
    args = options.parse_args()
    out = Path(os.environ['QA_EVIDENCE_DIR'])
    for name in args.players.split(','):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            result = await live(name, args.weeks, root)
        (out / f'lifecycle-{name}-{args.weeks}.json').write_text(json.dumps(result, ensure_ascii=False))
        print(json.dumps({k: v for k, v in result.items() if k not in ('weekly', 'marks')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
