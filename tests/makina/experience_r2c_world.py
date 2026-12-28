"""A local command room with synthetic scores. Even the long-lived accounts earn their assets by playing."""
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from experience import iso
from experience_r2 import DAY, Room
from sakura_taiko_core.parser.hiroba import BADGE_NAME_TO_RANK
from sakura_taiko_core.score.scoreline import RATING_CONFIG
from taiko_bot.makina import collection, release_calendar, views, weekly_budget
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.presentation.models import RenderedReply
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start
from taiko_bot.makina.service import handle_text, sync_sheet_delivery

START = release_calendar.ANCHOR + 9 * 3600
TITLES = (
    '风铃邮局', '风，走过立交桥', '拨开夏天', '小雨のち晴れ', '青梅落在屋檐上', '背着鼓去旅行',
    '小小花火', '今夜开到海边', '山顶有朵云', '青空快车', '七月的最后一场日落 ～The Long Way to the Station～',
    '月光修理店', '逆风纸飞机', '窗外有只猫', '夜行绘卷', '巴士与蝉鸣', '茶会のあとで', '静かな灯',
    '云海上的独奏', '纸风车', '粉红色吉他', 'Lighthouse 07', '黄昏探险队', '星のたより',
)
# These fictional charts have a nominal maximum of one million. No score or rating is fetched from a player.
RANKS = tuple((round(RATING_CONFIG[rating]['ratio'] * 1_000_000), BADGE_NAME_TO_RANK[badge])
              for rating, badge in (('goku', 'rainbow'), ('ziya', 'purple'), ('fenya', 'pink'), ('jinya', 'gold'),
                                    ('yincui', 'silver'), ('tongcui', 'bronze'), ('baicui', 'white')))


def _score(score):
    return dict(high_score=score, best_score_rank=next((rank for need, rank in RANKS if score >= need), 0))


def _song(number):
    title = TITLES[number - 1] if number <= len(TITLES) else f'旧唱片第 {number} 号'
    return dict(id=number, song_name=title, shelf_status=0, level_4=4 + number % 7)


def _old(number, known, veteran):
    played = number <= known
    combo = veteran and played and number % 3 != 0
    perfect = combo and number % 2 == 0
    best = {2: 899_590, 4: 792_000, 10: 898_800, 12: 890_600}.get(number, 820_000)
    best = 1_000_000 if perfect else 987_000 if combo else best if played else 0
    return dict(song_no=number, level=4, **_score(best), stage_cnt=8 if played else 0, clear_cnt=int(played),
                full_combo_cnt=int(combo), dondaful_combo_cnt=int(perfect),
                crown='dondaful' if perfect else 'gold' if combo else 'silver' if played else 'none',
                update_datetime=iso(START - 60 * DAY))


class Studio(Room):
    channel = None
    def __init__(self, root, alias, *, known=18, veteran=False):
        self.alias = alias
        if 'TAIKO_DA2_RUN_ID' in os.environ or not Path(root).resolve().is_relative_to(
                Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)):
            raise ValueError('请用 QA 临时目录及隔离的 SQLite 环境')
        super().__init__(root, empty=True, delivered=False)
        self.now, self.serial = START, 0
        self.catalog = [_song(i + 1) for i in range(max(len(TITLES), known))]
        for leaf in ('song_data.json', 'song_data_raw.json'):
            (self.fx.songs / leaf).write_text(json.dumps(self.catalog, ensure_ascii=False), encoding='utf-8')
        self.rows = [_old(item['id'], known, veteran) for item in self.catalog]
        self.publish(self.now - 60)

    def publish(self, sync_at):
        self.fx.publish(dict(songs=deepcopy(self.rows), profile=dict(mydon_name=self.alias),
                             _meta=dict(source=self.fx.source, source_account=self.fx.player,
                                        merge_topology=[], synced_at=iso(sync_at))))

    def sheet(self):
        """A synthetic pool. Only the native sheet receipt and sync can create actual recommendation goals."""
        pool = self.pool()
        for card in pool:
            song = self.catalog[int(card['family'].split(':')[1]) - 1]
            card.update(title=song['song_name'], stars=song['level_4'])
            if card['module'] == 'pb':
                card['evidence']['b4'] = dict(actionability=dict(
                    readiness='reasonable_stretch' if song['id'] == 10 else 'ready_now'))
            if card['module'] == 'flag':
                card.update(target=800_000, lifecycle=dict(field='best_score_rank', threshold=BADGE_NAME_TO_RANK['gold']))
        self.now += 30
        self.fx.offer(pool)
        self.deliver()
        sync_sheet_delivery(self.fx.reader, self.fx.actor, self.fx.player, self.engine, self.now)

    def play(self, songs, score=0, *, combo=False, perfect=False):
        """One new result per song with its own play timestamp. Publish once at the end of the outing."""
        for number in songs:
            row = self.row(number)
            self.now += 240
            best = max(row['high_score'], 1_000_000 if perfect else score or 680_000)
            row.update(_score(best), stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                       full_combo_cnt=row['full_combo_cnt'] + int(combo or perfect),
                       dondaful_combo_cnt=row['dondaful_combo_cnt'] + int(perfect), update_datetime=iso(self.now - 20))
            row['crown'] = 'dondaful' if row['dondaful_combo_cnt'] else 'gold' if row['full_combo_cnt'] else 'silver'
        self.publish(self.now - 5)

    def day(self, index):
        target = START + index * DAY
        if target < self.now:
            raise ValueError('合成时钟不能倒退')
        self.now = target

    async def start_step(self, command):
        # A standalone legacy goal request now opens a preview on QQ. Follow
        # its delivered choice, exactly as we do for a goal in a branch.
        if self.channel and self.channel.kind != 'onebot' and parse(command).verb == 'r2.goal':
            preview = await self.say(command)
            assert preview.screen.feature.piece.number == parse(command).number
            button = dict(self.channel.buttons)['设为收藏目标']
            assert button.reference
            return button
        return command

    async def say(self, command):
        parsed = parse(command)
        if (parsed is None or parsed.page_name == '用法') and not getattr(command, 'reference', None):
            raise ValueError(f'没有接通的指令 {command!r}')
        replies = []

        async def receive(reply, verify):
            result = None
            if self.channel:
                result = await self.channel.post(reply, verify)
            elif verify:
                verify()
            else:
                # Public help is rendered without a bound user's authorization grant.
                assert parsed.page_name in ('帮助', '用法')
            replies.append(reply)
            return result

        async def text_only(text, verify, *, controls):
            if verify:
                verify()
            reply = RenderedReply(text, controls)
            result = None
            if self.channel:
                result = await self.channel.post(reply, verify)
            replies.append(reply)
            return result
        self.serial += 1
        self.now += 15
        await handle_text(self.fx.actor, command, self.fx.reader, self.engine, text_only, clock=lambda: self.now,
                          send_rendered=receive, **(self.channel.event(command, self.serial) if self.channel
                                                    else dict(request_key=f'review/{self.serial}')))
        reply, = replies
        return reply

    @contextmanager
    def branch(self):
        """One alternative to a recorded step. Copy only this disposable ledger, leave the original untouched."""
        engine, now, serial = self.engine, self.now, self.serial
        with tempfile.TemporaryDirectory(dir=self.fx.root) as branch:
            clone = Path(branch) / 'growth.sqlite3'
            with engine.ledger.snapshot() as original, closing(sqlite3.connect(clone)) as copy:
                if original is None:
                    raise RuntimeError('分支需要先打开档案')
                original.backup(copy)
            self.engine = GrowthEngine(clone)
            try:
                yield
            finally:
                self.engine, self.now, self.serial = engine, now, serial

    @property
    def stamp(self):
        return datetime.fromtimestamp(self.now, SHANGHAI).strftime('%Y.%m.%d %H:%M')

    def totals(self):
        with self.engine.ledger.snapshot() as db:
            if db is None:
                return {}
            player, week = self.fx.player, week_start(self.now)
            profile = views.profile_view(db, player, self.engine.rules)
            _, used, growth = weekly_budget.week_value(db, player, week)

            def count(table, condition=''):
                return db.execute(f'SELECT COUNT(*) FROM {table} WHERE player=? {condition}', (player,)).fetchone()[0]
            return dict(exp=profile['exp'], level=profile['level'], sand=collection.available_sand(db, player),
                        bond=profile['bond'], slots=used, growth=growth, memories=count('personal_memory'),
                        favorites=count('personal_memory', 'AND favorite_at IS NOT NULL'), purchases=count('purchase'),
                        checklist=count('practice_checklist'), visits=count('makina_visit'), targets=count('practice_target'),
                        plays=count('practice_event', "AND kind='play'"), rewards=count('reward'))


async def history(room, weeks, songs, *, sheet=False, letters=False, improve=False):
    await room.say('makina')
    if sheet:
        room.sheet()
    for index in weeks:
        if index:
            room.day(index * 7)
            if letters:
                await room.say('makina 回信')
        room.play(songs, 831_000 + index * 500 if improve else 0)
        await room.say('makina 结算')


async def prepare(root, actor):
    """The exact same accounts are available from the CLI and the clickable review."""
    room = Studio(root, actor.alias, known=actor.known, veteran=actor.slug == 'legacy')
    if actor.slug == 'mixed':
        await history(room, range(4), (11, 13), sheet=True, letters=True, improve=True)
        room.day(28)
    elif actor.slug == 'shop':
        await history(room, range(4), tuple(range(1, 13)))
        room.day(28)
    elif actor.slug == 'stuck':
        await history(room, range(5), (10,), sheet=True)
        room.day(35)
    elif actor.slug == 'return':
        await history(room, (0,), (10, 13), sheet=True)
        room.day(47)
    elif actor.slug == 'year':
        await history(room, range(0, 52, 4), (7, 11, 13), improve=True)
        await room.say('makina 称呼 小夏')
        room.day(366)
    elif actor.slug == 'max':
        await room.say('makina')
        for week in range(1, 101):
            room.play(range(1, 13), 820_000 + week * 100)
            await room.say('makina 结算')
            if room.totals()['level'] == room.engine.rules['level_cap']:
                break
            room.now = START + week * WEEK
        else:
            raise AssertionError('一百周后仍未满级')
        room.now += WEEK
    return room
