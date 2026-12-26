"""R2.2 personal memories: one keepsake per verified experience, favourites and share previews.

Facts come from shared_experience only. A row keeps its identity and number for
good; later evidence refines it. Scores from before Makina never enter here.
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import re

from taiko_bot import goal_levels
from taiko_bot.portfolio.acceptance import digest
from . import goal_rewards, keepsake_repair, memories, practice_revision, shared_experience, sharing, voice
from .display_catalog import load_catalog
from .economy import load_rules
from .features import Hint
from .ledger import encode
from .presentation import keepsakes as views
from .presentation.keepsakes import KeepsakeCard, MemoryDetail, MemoryItem, MemoryList, ShareScreen
from .qq import Command
from .reward_weeks import SHANGHAI, WEEK, week_start
from .shared_experience_history import _six_months_apart
from .shared_experience_query import context

PAGES = {'个人回忆': 'personal_memories', '整理回忆': 'personal_memories', '回忆卡': 'memory_card',
         '收藏回忆': 'memory_card', '取消收藏': 'memory_card', '分享': 'share_preview',
         '确认分享': 'share_card', '取消分享': 'share_cancel'}
FILTERS = {'全部': (), '收藏': (), '突破': ('long', 'gold', 'goal', 'debut', 'pb'), '皇冠': ('perfect', 'combo', 'clear'),
           '长期': ('long', 'approach', 'song'), '重逢': (), '纪念日': ('first', 'day')}
PAGE_SIZE = 4
# The main thing a card is about. A later, rarer fact may promote the same card.
RANK = ('play', 'clear', 'pb', 'approach', 'goal', 'debut', 'gold', 'combo', 'reunion', 'perfect', 'long', 'first')
# These compete for a few places a week. A long wait, a reunion or a first is always kept.
QUOTA = ('clear', 'pb', 'approach', 'goal', 'debut', 'gold', 'combo', 'perfect', 'song')
ORDINARY, RARE = 3, 6
# A goal met on the next weekly visit is ordinary. Waiting means an earlier try that didn't make it, or half a year.
TRIED, HALF_YEAR = WEEK, 180
QUIET_FOR = 20  # cards before a quote may return, as long as another one fits
BATCH, CHARTS = 144, 40
PROGRESS = 'memories.progress'
REUNION = '%"months":%'
_IN_QUOTA = 'kind IN (' + ','.join(f"'{kind}'" for kind in QUOTA) + ')'

parse_list = re.compile(r'个人回忆(?:\s+(' + '|'.join(FILTERS) + r'))?(?:\s+(?:第)?([1-9][0-9]{0,5})(?:页)?)?')
parse_card = re.compile(r'(回忆卡|收藏回忆|取消收藏)\s+#?([1-9][0-9]{0,8})')


def parse(tail):
    if match := parse_list.fullmatch(tail):
        return Command('个人回忆', page=int(match[2] or 1), preference=match[1])
    if tail == '整理回忆':
        return Command(tail, 'r2.tidy')
    if match := parse_card.fullmatch(tail):
        verb = {'收藏回忆': 'r2.favorite', '取消收藏': 'r2.unfavorite'}.get(match[1], 'view')
        return Command(match[1], verb, int(match[2]))
    return sharing.parse(tail)


@dataclass(frozen=True, slots=True)
class Memory:
    """A stored keepsake, facts only. title() and card() supply the words."""
    key: str
    number: int
    kind: str
    chart: str
    sort_at: int
    occurred_at: int | None
    interval_start: int | None
    interval_end: int | None
    detail: dict
    recorded_at: int
    updated_at: int
    revision: int
    favorite_at: int | None


def _memory(row):
    return Memory(row['memory_key'], row['number'], row['kind'], row['chart'], row['sort_at'], row['occurred_at'],
                  row['interval_start'], row['interval_end'], json.loads(row['detail']), row['recorded_at'],
                  row['updated_at'], row['revision'], row['favorite_at'])


# Reads used by this page, the home page, letters and chapters.

def latest(conn, player, limit=3):
    return tuple(_memory(row) for row in conn.execute(
        'SELECT * FROM personal_memory WHERE player=? ORDER BY sort_at DESC,number DESC LIMIT ?', (player, limit)))


def representative(conn, player, start, end, limit=3):
    """The memories that best stand for [start, end), at most one per chart, never an undated one."""
    order = ' '.join(f"WHEN '{kind}' THEN {rank}" for rank, kind in enumerate(RANK, 2))
    rows = conn.execute(f"""SELECT * FROM personal_memory WHERE player=? AND sort_at>=? AND sort_at<?
        AND (occurred_at IS NOT NULL OR interval_start>=?)
        ORDER BY CASE WHEN favorite_at IS NULL THEN 0 ELSE 1 END DESC,
                 CASE kind {order} WHEN 'day' THEN 0 ELSE 1 END DESC,sort_at DESC,number DESC LIMIT ?""",
        (player, start, end, start, 8 * limit))
    chosen, charts = [], set()
    for row in map(_memory, rows):
        if row.chart and row.chart in charts:
            continue
        charts.add(row.chart)
        chosen.append(row)
        if len(chosen) == limit:
            break
    return tuple(chosen)


def on_this_day(conn, player, now, limit=2):
    """Earlier years only, and only where the play itself has a trusted Shanghai date."""
    first = conn.execute('SELECT MIN(sort_at) FROM personal_memory WHERE player=?', (player,)).fetchone()[0]
    if first is None:
        return ()
    today = datetime.fromtimestamp(now, SHANGHAI).date()
    ranges = []
    for year in range(datetime.fromtimestamp(first, SHANGHAI).year, today.year):
        if today.day <= monthrange(year, today.month)[1]:
            start = memories.midnight(today.replace(year=year))
            ranges += [start, start + 86400]
    if not ranges:
        return ()
    where = ' OR '.join('sort_at>=? AND sort_at<?' for _ in range(len(ranges) // 2))
    return tuple(_memory(row) for row in conn.execute(
        f'SELECT * FROM personal_memory WHERE player=? AND occurred_at IS NOT NULL '
        f"AND kind<>'day' AND ({where}) "
        'ORDER BY sort_at DESC,number DESC LIMIT ?', (player, *ranges, limit)))


def by_number(conn, player, number):
    row = conn.execute('SELECT * FROM personal_memory WHERE player=? AND number=?', (player, number)).fetchone()
    return _memory(row) if row else None


# Settlement. Every write below is derived, repeatable and bounded per visit.

def _load(conn, player):
    row = conn.execute('SELECT value FROM makina_setting WHERE player=? AND name=?', (player, PROGRESS)).fetchone()
    return json.loads(row[0]) if row else None


def _save(conn, player, progress, now):
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) ON CONFLICT(player,name) '
                 'DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (player, PROGRESS, encode(progress), now))


def _crosses(item, *lines):
    return any(item.pb_before < line <= item.pb_after for line in lines)


def _tags(item, long):
    tags = [name for name, known in (
        ('long', long), ('perfect', item.crown == 'dondaful_combo'), ('combo', item.crown == 'full_combo'),
        ('clear', item.crown == 'clear'), ('gold', item.gold), ('goal', item.goal), ('pb', item.pb_delta),
        ('debut', '一鸣惊人' in item.labels), ('approach', '一次次靠近' in item.labels),
        ('origin', '从初见到全连' in item.labels), ('first_play', item.first_play)) if known]
    return tags


def _weigh(item, long):
    """(kind, weight) of an experience worth its own card. None stays in 共同经历, where every 100 points count."""
    if long:
        return 'long', 100
    if item.crown == 'dondaful_combo':
        return 'perfect', 95
    if item.crown == 'full_combo':
        return 'combo', 92 if item.goal and item.goal_kind == 'full_combo' else 80
    stretch = item.level == 'stretch'
    if item.gold and stretch:
        return 'gold', 75
    if '一次次靠近' in item.labels:
        return ('gold' if item.gold else 'goal' if item.goal else 'approach'), 85 if item.goal else 70
    if item.goal and stretch:
        return 'goal', 65
    if '一鸣惊人' in item.labels:
        return 'debut', 60
    if item.pb_delta:
        if item.pb_delta >= 50_000 or _crosses(item, 950_000, 1_000_000):
            return 'pb', 85
        if item.pb_delta >= 20_000 or _crosses(item, 900_000):
            return 'pb', 55
    if item.crown == 'clear' and item.goal:
        return 'clear', 50
    return None


def _target(item):
    if item.goal or item.gold:
        return item.target_id
    return item.progress_target_id if '一次次靠近' in item.labels else None


class _Album:
    """The cards touching one batch of charts, inside the settlement's writer transaction."""

    def __init__(self, conn, grant, now, bond):
        self.conn, self.grant, self.now, self.bond = conn, grant, now, bond
        self.player = grant.player_id
        self.rows, self.added, self.news, self.copies, self.known, self.spent = {}, [], 0, None, {}, set()
        self.milestones = {}

    def load(self, charts):
        charts = [chart for chart in set(charts) if chart not in self.rows]
        self.rows.update({chart: [] for chart in charts})
        if charts:
            for row in self.conn.execute('SELECT * FROM personal_memory WHERE player=? AND chart IN ('
                                         + ','.join('?' for _ in charts) + ')', (self.player, *charts)):
                self.rows[row['chart']].append(_memory(row))

    def find(self, item, key):
        rows = self.rows[item.chart]
        same = next((row for row in rows if row.key == key), None)
        keys = set(item.keys)
        # A bookmark can keep the old endpoint's storage key after its
        # breakthrough was located on a different play. Only the surviving
        # aliases may link such a card to an earlier slice of the album.
        if (same and key.startswith('practice/') and same.detail.get('keys')
                and keys.isdisjoint(same.detail['keys'])):
            same = None
        return same or next((row for row in rows if keys.intersection(row.detail.get('keys', ()))), None)

    def verified(self, item):
        """This chart's recent plays and best scores up to the item, rechecked under the current grant."""
        if item.cursor not in self.known:
            self.known[item.cursor] = tuple(context(self.conn, self.grant, self.now, {item.chart: item.cursor}, archive=True))
        return self.known[item.cursor]

    def quote(self, kind, facts):
        """Chosen once, so the same card always says the same thing."""
        if self.copies is None:
            self.copies = [(line, at) for detail, at in self.conn.execute(
                'SELECT detail,recorded_at FROM personal_memory WHERE player=? ORDER BY number DESC LIMIT ?',
                (self.player, voice.WINDOW)) if (line := json.loads(detail).get('line'))]
        fitting = {line.id for line in voice.options('memory_card', facts, self.bond)}
        for once in fitting & voice.ONCE - self.spent:
            if self.conn.execute('SELECT 1 FROM personal_memory WHERE player=? AND detail LIKE ? LIMIT 1',
                                 (self.player, f'%"{once}"%')).fetchone():
                self.spent.add(once)
        fresh = fitting - self.spent - {key for key, _ in self.copies[:QUIET_FOR]}
        line = voice.choose('memory_card', facts, self.bond, self.now, tuple(self.copies) or (('', 0),),
                            only=fresh or fitting - self.spent)
        if line.scene != 'memory_card':
            return ''
        self.spent.update(voice.ONCE & {line.id})
        self.copies.insert(0, (line.id, self.now))
        return line.id

    def full(self, sort_at, weight):
        week = week_start(sort_at)
        used = self.conn.execute(f'SELECT COUNT(*) FROM personal_memory WHERE player=? AND sort_at>=? AND sort_at<? '
                                 f'AND {_IN_QUOTA}', (self.player, week, week + WEEK)).fetchone()[0]
        return used, RARE if weight >= 80 else ORDINARY

    def insert(self, key, kind, chart, clock, detail, sort_at, item=None):
        if item and any(row.key == key for row in self.rows[chart]):
            # The original number followed an earlier milestone. Give a
            # genuinely separate, qualifying play its own storage key.
            key = f'play/{item.play_id or item.cursor}'
        number = self.conn.execute('SELECT COALESCE(MAX(number),0)+1 FROM personal_memory WHERE player=?',
                                   (self.player,)).fetchone()[0]
        detail = {name: value for name, value in detail.items() if value not in (None, [], '')}
        if quote := self.quote(kind, _voice_facts(kind, detail)):
            detail['line'] = quote
        self.conn.execute(
            'INSERT INTO personal_memory(player,memory_key,number,kind,chart,sort_at,occurred_at,interval_start,'
            'interval_end,detail,recorded_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(player,memory_key) DO NOTHING',
            (self.player, key, number, kind, chart, sort_at, *clock, encode(detail), self.now, self.now))
        row = Memory(key, number, kind, chart, sort_at, *clock, detail, self.now, self.now, 1, None)
        self.rows.setdefault(chart, []).append(row)
        self.added.append(number)
        self.news += item is not None and item.observed_at == self.now
        return row

    def update(self, row, kind, clock, detail, sort_at):
        detail = {name: value for name, value in detail.items() if value not in (None, [], '')}
        if (kind, clock, detail, sort_at) == (
                row.kind, (row.occurred_at, row.interval_start, row.interval_end), row.detail, row.sort_at):
            return row
        if kind != row.kind and kind != 'amended':
            detail.pop('line', None)
            if quote := self.quote(kind, _voice_facts(kind, detail)):
                detail['line'] = quote
        # Still the settlement that created it: a tag found a moment later is not a correction.
        revision = row.revision + int(row.recorded_at != self.now)
        self.conn.execute(
            'UPDATE personal_memory SET kind=?,sort_at=?,occurred_at=?,interval_start=?,interval_end=?,detail=?,'
            'updated_at=?,revision=? WHERE player=? AND memory_key=?',
            (kind, sort_at, *clock, encode(detail), self.now, revision, self.player, row.key))
        fresh = Memory(row.key, row.number, kind, row.chart, sort_at, *clock, detail, row.recorded_at, self.now,
                       revision, row.favorite_at)
        self.rows[row.chart] = [fresh if other.key == row.key else other for other in self.rows[row.chart]]
        return fresh


def _clock(item):
    return item.occurred_at, item.interval_start, item.interval_end


def _sort(clock, observed):
    return clock[0] or clock[2] or observed


def _origin(conn, player, target):
    """Where a delivered goal started: its first acknowledged card and frozen best score."""
    row = conn.execute('SELECT started_at,baseline,spec FROM practice_target WHERE player=? AND id=?',
                       (player, target)).fetchone()
    if not row or not row['baseline']:
        return {}
    predicate = json.loads(row['spec']).get('predicate') or {}
    line = (predicate.get('lifecycle') or {}).get('threshold')
    score = (json.loads(row['baseline']).get('record') or {}).get('high_score')
    return dict(start_at=row['started_at'], start_score=score if type(score) is int and score > 0 else None,
                aim=line if predicate.get('module') == 'pb' and type(line) is int else None)


def _waited(album, item):
    """Long for this player too: tried in an earlier week and not there yet, or half a year after the goal arrived."""
    if not item.long_days or item.long_days >= HALF_YEAR:
        return bool(item.long_days)
    start = album.conn.execute('SELECT started_at FROM practice_target WHERE player=? AND id=?',
                               (album.player, item.target_id)).fetchone()
    passed = item.occurred_at or item.interval_start
    return bool(start and passed) and any(
        play.kind == 'play' and start[0] < (play.occurred_at or play.interval_start or 0)
        and (play.occurred_at or play.interval_end or passed) + TRIED <= passed for play in album.verified(item))


def _facts(album, item, tags):
    target = _target(item)
    steps = item.progress_count if 'approach' in tags else None
    detail = dict(keys=list(item.keys), tags=sorted(tags), before=item.pb_before, after=item.pb_after,
                  delta=item.pb_delta, crown=item.crown, days=item.long_days, level=item.level,
                  goal_kind=item.goal_kind, steps=steps, gap=item.gap if steps else None)
    if target:
        detail.update(_origin(album.conn, album.player, target), target=target)
    return detail


def _reunion(album, item):
    """The nearest known earlier play itself has to be six calendar months away."""
    if '久别重逢' not in item.labels:
        return None
    # Half a year is at least 181 days. Most familiar charts were played more recently than that, and one
    # index probe shows it without replaying their evidence.
    ids = item.event_ids
    clocks = album.conn.execute("SELECT id,COALESCE(occurred_at,interval_start) FROM practice_event WHERE player=? "
                                "AND kind='play' AND id IN (" + ','.join('?' * len(ids)) + ') ORDER BY id LIMIT 1',
                                (album.player, *ids)).fetchone()
    last = clocks and album.conn.execute(
        "SELECT COALESCE(occurred_at,interval_end) FROM practice_event e WHERE player=? AND chart=? AND kind='play' "
        'AND id<? AND ' + practice_revision.current() + ' ORDER BY id DESC LIMIT 1',
        (album.player, item.chart, clocks[0])).fetchone()
    if not last or not last[0] or not clocks[1] or clocks[1] - last[0] < 180 * 86400:
        return None
    plays = sorted((f for f in album.verified(item) if f.kind == 'play'), key=lambda f: f.current['sequence'])
    here = next((i for i, f in enumerate(plays) if f.id in item.event_ids), 0)
    if not here:
        return None
    earlier, play = plays[here - 1], plays[here]
    nearest = album.conn.execute("SELECT MAX(id) FROM practice_event e WHERE player=? AND chart=? AND kind='play' "
                                 "AND id<? AND " + practice_revision.current(),
                                 (album.player, item.chart, play.id)).fetchone()[0]
    if nearest != earlier.id or not _six_months_apart(earlier, play):
        return None
    was, now = (datetime.fromtimestamp(t, SHANGHAI) for t in (
        earlier.occurred_at or earlier.interval_end, play.occurred_at or play.interval_start))
    months = (now.year - was.year) * 12 + now.month - was.month - ((now.day, now.time()) < (was.day, was.time()))
    return dict(previous_at=earlier.occurred_at, previous_start=earlier.interval_start,
                previous_end=earlier.interval_end, months=max(6, months))


def _merge(album, row, item, kind, detail):
    """Refine a stored card. A pass keeps its own date when gold arrives later."""
    old = row.detail
    clock, stored = _clock(item), (row.occurred_at, row.interval_start, row.interval_end)
    sort_at = _sort(clock, item.observed_at)
    if row.kind == 'amended':
        # A newly verified pass can reuse its original numbered slot.
        return album.update(row, kind or 'play', clock, detail, sort_at)
    reached = 'goal' in old.get('tags', ())
    if item.goal:
        lead = True
    elif row.key.startswith('goal/'):
        # Another step toward an open goal. Once reached, only the pass itself may move the date.
        lead = not reached and not (item.gold and row.kind != 'approach') and sort_at >= row.sort_at
    else:
        lead = item.key == row.key and (clock[0] is not None or row.occurred_at is None)
    detail = {name: value for name, value in detail.items() if value is not None}
    merged = {**old, **detail} if lead else {**detail, **old}
    merged['keys'] = list(dict.fromkeys((*old.get('keys', ()), *detail['keys'])))[:48]
    merged['tags'] = sorted({*old.get('tags', ()), *detail['tags']})
    for name, choose in (('steps', max), ('days', max), ('gap', min)):
        if name in old and name in detail:
            merged[name] = choose(old[name], detail[name])
    same_target = detail.get('target') is not None and detail['target'] == old.get('target')
    if same_target and item.gold and not item.goal and reached:
        merged.update(gold_at=clock[0], gold_start=clock[1], gold_end=clock[2])
    elif same_target and item.goal and not item.gold and not reached and 'gold' in old.get('tags', ()):
        # History is imported newest slice first. The higher grade may
        # already have its own card by the time the ordinary pass arrives.
        merged.update(gold_at=stored[0], gold_start=stored[1], gold_end=stored[2])
    if same_target and later_gold(merged):
        best = max(old.get('after', 0), detail.get('after', 0))
        if best:
            merged['after'] = best
    if kind and row.kind in RANK and RANK.index(kind) > RANK.index(row.kind):
        new_kind = kind
    else:
        new_kind = row.kind
    if not lead:
        clock, sort_at = stored, row.sort_at
    elif clock == stored:
        sort_at = row.sort_at  # an undated card doesn't travel when its evidence is read again
    album.update(row, new_kind, clock, merged, sort_at)


def _song(album, item):
    """Small steps on one chart add up in one card instead of vanishing or becoming a hundred cards."""
    key = 'song/' + item.chart
    row = next((r for r in album.rows[item.chart] if r.key == key), None)
    weeks = item.recorded_weeks // 4 * 4
    steps = ()
    if item.pb_delta and (row or item.cursor in album.known or album.conn.execute(
            "SELECT COUNT(*) FROM (SELECT id FROM practice_event e WHERE player=? AND chart=? AND kind='growth-pb' "
            'AND id<=? AND ' + practice_revision.current() + ' LIMIT 3) few',
            (album.player, item.chart, item.cursor)).fetchone()[0] >= 3):
        steps = {(f.previous['record']['high_score'], f.current['record']['high_score'])
                 for f in album.verified(item) if f.kind == 'growth-pb'}
    if not (weeks or len(steps) >= 3 or row and steps):
        return
    detail = dict(row.detail) if row else dict(tags=['song'])
    if steps:
        detail.update(before=min([detail.get('before', 1 << 40), *(a for a, _ in steps)]),
                      after=max([detail.get('after', 0), *(b for _, b in steps)]),
                      steps=max(detail.get('steps', 0), len(steps)))
        detail['delta'] = detail['after'] - detail['before']
    if weeks:
        detail['weeks'] = max(weeks, detail.get('weeks', 0))
    clock = _clock(item)
    sort_at = _sort(clock, item.observed_at)
    if row:
        if detail == row.detail:
            return
        if sort_at < row.sort_at:
            clock, sort_at = (row.occurred_at, row.interval_start, row.interval_end), row.sort_at
        album.update(row, 'song', clock, detail, sort_at)
    else:
        used, allowed = album.full(sort_at, 0)
        if used < allowed:
            album.insert(key, 'song', item.chart, clock, detail, sort_at, item)


def _collect(album, items, first=None):
    """Update known cards, then keep the most telling new ones of each week. Oldest first gets the lower number."""
    album.load(item.chart for item in items)
    offers, reunions = {}, {}
    waited = {item.cursor: _waited(album, item) for item in items}
    for item in items:
        reunion = reunions[item.cursor] = _reunion(album, item)
        choice = _weigh(item, waited[item.cursor])
        if reunion and (not choice or RANK.index(choice[0]) < RANK.index('reunion')):
            choice = 'reunion', 100
        target = _target(item)
        key = f'goal/{target}' if target else item.key
        if choice and not album.find(item, key):
            offers[key] = max(offers.get(key, (0,)), (choice[1], item.cursor, choice[0], _sort(_clock(item), item.observed_at)))
    accepted, used = set(first or ()), {}
    for key, (weight, _, kind, sort_at) in sorted(offers.items(), key=lambda pair: (-pair[1][0], pair[1][1])):
        if kind not in QUOTA:
            accepted.add(key)
            continue
        week = week_start(sort_at)
        count, allowed = album.full(sort_at, weight)
        if count + used.get(week, 0) < allowed:
            used[week] = used.get(week, 0) + 1
            accepted.add(key)
    for item in sorted(items, key=lambda i: i.cursor):
        tags, reunion = _tags(item, waited[item.cursor]), reunions[item.cursor]
        # Card selection and merging may suppress a tag or move the card's
        # date. Earn fixed pages from the verified experience before either.
        if item.long_days:
            album.milestones.setdefault('long', memories.Moment(item.occurred_at, item.chart))
        if 'debut' in tags:
            album.milestones.setdefault('debut', memories.Moment(item.debut_at, item.chart))
        if reunion:
            album.milestones.setdefault('reunion', memories.Moment(item.play_at, item.chart))
        choice = _weigh(item, waited[item.cursor])
        kind = choice[0] if choice else None
        if reunion:
            tags.append('reunion')
            if not kind or RANK.index(kind) < RANK.index('reunion'):
                kind = 'reunion'
        target = _target(item)
        key = f'goal/{target}' if target else item.key
        if first and key in first:
            tags.append('first_' + first[key])
            kind = 'first' if first[key] == 'practice' else kind or ('gold' if item.gold else 'goal')
        row = album.find(item, key)
        if row or key in accepted:
            detail = dict(_facts(album, item, tags), **(reunion or {}))
            if row:
                graded = 'gold' if item.gold else 'goal' if item.goal else None
                _merge(album, row, item, max((k for k in (kind, graded) if k), key=RANK.index, default=None), detail)
            else:
                clock = _clock(item)
                album.insert(key, kind, item.chart, clock, detail, _sort(clock, item.observed_at), item)
        else:
            _song(album, item)


def _window(conn, player, before, floor):
    """The next slice of facts below an id: a bounded number of events and of charts."""
    pairs, low, count = set(), before, 0
    rows = conn.execute('SELECT id,chart,publication FROM practice_event WHERE player=? AND id<? AND id>? '
                        'ORDER BY id DESC LIMIT ?', (player, before, floor, BATCH)).fetchall()
    for number, chart, publication in rows:
        if (chart, publication) not in pairs and len(pairs) == CHARTS:
            return low, max(len(pairs), -(-count // 12))
        pairs.add((chart, publication))
        low, count = number, count + 1
    # Short of a full slice there is nothing further down.
    return low if len(rows) == BATCH else floor + 1, max(len(pairs), -(-count // 12))


def _read(album, before, floor):
    low, limit = _window(album.conn, album.player, before, floor)
    if limit:
        items = shared_experience.recent(album.conn, album.grant, album.now, limit=min(47, limit), before=before, enrich=True,
                                         known=album.known, archive=True)
        _collect(album, [item for item in items if item.cursor >= low])
    return low


def _older(album, progress, slices):
    """Sort a veteran's earlier shared facts a slice at a time, newest first."""
    for _ in range(slices):
        if not progress['back']:
            return
        low = _read(album, progress['back'], 0)
        progress['back'] = low if low > 1 else 0


# Which facts count, and how many are read per visit.
FIRSTS = {'practice': (('play',), 1000), 'goal': (('goal',), 200), 'gold': (('goal', 'gold'), 200)}


def _proofs(conn, player, name, after):
    """(id, [earliest, latest, id, chart, publication] or None) of the next facts that could be this first."""
    kinds, limit = FIRSTS[name]
    rows = conn.execute(
        'SELECT e.id,e.kind,e.chart,e.publication,e.occurred_at,e.interval_start,e.interval_end,e.observed_at,'
        'CASE WHEN e.detail LIKE ? OR e.detail LIKE ? THEN 1 ELSE 0 END AS single,'
        '(SELECT t.started_at FROM practice_target t WHERE t.player=e.player AND t.id=e.target_id) AS started'
        + (',e.spec,e.detail' if name != 'practice' else '') + ' FROM practice_event e WHERE e.player=? AND e.id>? '
        'AND e.kind IN (' + ','.join('?' for _ in kinds) + ') '
        + 'AND ' + practice_revision.current() + ' ORDER BY e.id LIMIT ?',
        ('%"delta":1,%', '%"delta":1}%', player, after, *kinds, limit)).fetchall()
    for row in rows:
        if name != 'practice':
            spec = json.loads(row['spec'])
            if not goal_rewards.counts(spec):
                yield row['id'], None
                continue
            if name == 'gold' and row['kind'] != 'gold':
                detail = json.loads(row['detail'])
                if not goal_rewards.confirmed(spec, detail):
                    yield row['id'], None
                    continue
                if clock := detail.get('gold_clock'):
                    row = dict(row, **clock)
        # The clock of several plays is that of the last one.
        latest = next(t for t in (row['occurred_at'], row['interval_end'], row['observed_at']) if t is not None)
        exact = row['occurred_at'] is not None and row['single']
        earliest = latest if exact else row['interval_start'] if row['interval_start'] is not None else row['started'] or 0
        yield row['id'], [earliest, latest, row['id'], row['chart'], row['publication']]


def _contenders(rows):
    """Only facts that may lie before the earliest end still matter. Exact ties can't, so a few stand for all."""
    rows = sorted(rows, key=lambda row: (row[1], row[2]))
    end = rows[0][1] if rows else 0
    ties = [row for row in rows if row[1] == end][:6]
    return ties + sorted(row for row in rows if row not in ties and row[0] < end)[:18]


def _stages(conn, player, rows):
    return {number: json.loads(detail)['current_observation']['record'].get('stage_cnt') or 0
            for number, detail in conn.execute('SELECT id,detail FROM practice_event WHERE player=? AND id IN ('
                                               + ','.join('?' for _ in rows) + ')', (player, *(row[2] for row in rows)))}


def _award(album, name, known):
    """Name the first only when nothing else could be earlier and it can be verified today. Never the next best."""
    conn, player, rows = album.conn, album.player, known['open']
    end = rows[0][1]
    if known['card'] and known['end'] == end:
        return
    lead, stages = rows[0], _stages(conn, player, rows)
    # A higher play counter on the same chart is a later play. Songs of one unordered session began together.
    rivals = [row[2] for row in rows[1:] if row[0] < end
              and not (row[3] == lead[3] and stages[row[2]] >= stages[lead[2]])
              and not (name == 'practice' and row[4] == lead[4])]
    basis = digest([lead[2], sorted(rivals), album.grant.binding_observation, album.grant.catalog_revision])
    if basis == known['basis']:
        return
    card = None
    for _, _, number, chart, publication in () if rivals else [row for row in rows if row[1] == end and row[3] == lead[3]]:
        anchor = conn.execute('SELECT MAX(id) FROM practice_event WHERE player=? AND chart=? AND publication=?',
                              (player, chart, publication)).fetchone()[0]
        item = next((i for i in shared_experience.recent(conn, album.grant, album.now, limit=2, before=anchor + 1,
                                                         enrich=True, archive=True) if number in i.event_ids), None)
        if item and (name == 'practice' or getattr(item, name)):
            target = _target(item)
            key = f'goal/{target}' if target else item.key
            _collect(album, (item,), {key: name})
            card = album.find(item, key).key
            break
    if known['card'] and known['card'] != card:
        _not_first(album, known['card'], name)
    known.update(card=card, end=end, basis=basis)


def _not_first(album, key, name):
    """An earlier one turned up. The card keeps its place and number and is told as what it still is."""
    row = album.conn.execute('SELECT * FROM personal_memory WHERE player=? AND memory_key=?', (album.player, key)).fetchone()
    if row:
        row = _memory(row)
        album.load([row.chart])
        tags = [tag for tag in row.detail.get('tags', ()) if tag != 'first_' + name]
        kind = row.kind
        if name == 'practice' and kind == 'first':
            kind = max((tag for tag in tags if tag in RANK), key=RANK.index, default='play')
        album.update(row, kind, (row.occurred_at, row.interval_start, row.interval_end), dict(row.detail, tags=tags),
                     row.sort_at)


def _firsts(album, progress, *, revised):
    """The first verified practice, goal and gold by the time of play. Late facts may move or remove the title."""
    conn, player = album.conn, album.player
    for name, (_, limit) in FIRSTS.items():
        known = progress['firsts'].get(name)
        if not isinstance(known, dict):
            row = conn.execute('SELECT memory_key FROM personal_memory WHERE player=? AND detail LIKE ? LIMIT 1',
                               (player, f'%"first_{name}"%')).fetchone()
            known = progress['firsts'][name] = dict(after=0, open=[], card=row[0] if row else None, end=None, basis='', more=False)
        # A retraction alone can invalidate a first, even when there is no
        # later play, pass or gold to enter the candidate list.
        if revised and practice_revision.retired(conn, player, (row[2] for row in known['open'])):
            if known['card']:
                _not_first(album, known['card'], name)
            known.update(after=0, open=[], card=None, end=None, basis='')
        found = list(_proofs(conn, player, name, known['after']))
        if found:
            known['after'] = found[-1][0]
            known['open'] = _contenders([*known['open'], *(row for _, row in found if row)])
        # A long history is read over several visits. Until its end nothing is called the first.
        known['more'] = len(found) == limit
        if known['open'] and not known['more']:
            _award(album, name, known)
        elif not known['open'] and not known['more'] and known['card']:
            _not_first(album, known['card'], name)
            known['card'] = None


def day_totals(conn, player, at):
    charts, days = conn.execute(
        'SELECT COUNT(DISTINCT chart),COUNT(DISTINCT CASE WHEN ' + memories.SAME_DAY + ' THEN ' + memories.DAY_NUMBER
        + " END) FROM practice_event e WHERE player=? AND kind='play' AND COALESCE(occurred_at,interval_end)<? AND "
        + practice_revision.current(), (player, at + 86400)).fetchone()
    return dict(charts=charts or None, practice_days=days or None)


def _days(album, progress):
    """30 days, 100 days and each year since Makina's first record of this player."""
    conn, player = album.conn, album.player
    met = conn.execute('SELECT created_at FROM player WHERE player=?', (player,)).fetchone()[0]
    start, today = (datetime.fromtimestamp(t, SHANGHAI).date() for t in (met, album.now))
    marks = [(f'met/{n}', start + timedelta(days=n), dict(together_days=n)) for n in (30, 100)]
    marks += [(f'year/{n}', memories.anniversary(start, n), dict(years=n)) for n in range(1, today.year - start.year + 1)]
    for key, day, facts in marks:
        if day > today or key in progress['days']:
            continue
        progress['days'].append(key)
        at = memories.midnight(day)
        album.insert(key, 'day', '', (at, None, None),
                     dict(facts, tags=['day'], start_at=met, **day_totals(conn, player, at)), at)


def settle(conn, grant, now, state):
    player = grant.player_id
    top = conn.execute('SELECT COALESCE(MAX(id),0) FROM practice_event WHERE player=?', (player,)).fetchone()[0]
    stored = _load(conn, player)
    if stored is None:
        # Facts from before this release are sorted gradually; only this settlement's are news.
        known = conn.execute('SELECT COALESCE(MAX(id),0) FROM practice_event WHERE player=? AND observed_at<?',
                             (player, now)).fetchone()[0]
        progress = dict(through=known, back=known + 1 if known else 0, firsts={}, days=[])
    else:
        progress = json.loads(encode(stored))
    counts = state['achievement_counts']
    album = _Album(conn, grant, now, max(1, min(10, counts.get('bond_level') or 1)))
    window = state.get('album_window')
    revised = not window or not window.raw or window.repaired
    if top > progress['through']:
        if stored and revised:
            keepsake_repair.reconcile(album, progress['through'], top)
        before = top + 1
        for _ in range(3):
            before = _read(album, before, progress['through'])
            if before <= progress['through'] + 1:
                break
        else:
            # An unusually large batch joins the older queue; known cards are only refreshed there.
            progress['back'] = max(progress['back'], before)
        progress['through'] = top
    if top and (stored is None or top > stored['through'] or any(
            isinstance(known, dict) and known['more'] for known in progress['firsts'].values())):
        _firsts(album, progress, revised=revised)
    _older(album, progress, 1)
    _days(album, progress)
    if progress != stored:
        _save(conn, player, progress, now)
    state['new_personal'] = album.news
    state['new_memories'].extend(memories.nodes(conn, player, counts, now, load_rules(),
                                                new_evidence=bool(state['settled']), milestones=album.milestones,
                                                window=state.get('album_window')))


def act(conn, grant, command, now):
    player, number = grant.player_id, command.number
    if command.verb == 'r2.tidy':
        progress = _load(conn, player)
        if not progress or not progress['back']:
            return 'memory_tidy'
        album = _Album(conn, grant, now, _bond(conn, player))
        _older(album, progress, 3)
        for key, moment in album.milestones.items():
            memories.remember(conn, player, key, moment)
        _save(conn, player, progress, now)
        return 'memory_tidied' if album.added else 'memory_tidy'
    if command.verb in ('r2.favorite', 'r2.unfavorite'):
        memory = by_number(conn, player, number)
        if not memory:
            return 'memory_missing'
        keep = command.verb == 'r2.favorite'
        if keep == (memory.favorite_at is not None):
            return 'memory_kept' if keep else 'memory_loose'
        conn.execute('UPDATE personal_memory SET favorite_at=? WHERE player=? AND number=?',
                     (now if keep else None, player, number))
        if keep and memories.remember(conn, player, 'favorite', memories.Moment(now, memory.chart)):
            return 'memory_first_favorite'
        return 'memory_favorite' if keep else 'memory_unfavorite'
    return sharing.act(conn, grant, command, now)


def _bond(conn, player):
    from .views import level_progress
    total = conn.execute('SELECT exp,bond FROM profile WHERE player=?', (player,)).fetchone()
    return level_progress(dict(total), load_rules())['bond_level']


# Words. One place turns stored facts into a card for the page, a preview, a letter or a chapter.

def _date(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y.%m.%d')


def date_text(occurred, start, end):
    if occurred:
        return _date(occurred)
    if start and end:
        dates = tuple(dict.fromkeys(map(_date, (start, end))))
        return dates[0] if len(dates) == 1 else '这段时间 · ' + ' 至 '.join(dates)
    return '日期没有完整记录'


CROWNS = dict(clear='通关皇冠', full_combo='全连皇冠', dondaful_combo='全良皇冠')
TAGS = dict(amended='修订', play='练习', first='起点', long='长期目标', perfect='全良', combo='全连', reunion='重逢',
            gold='金合格', goal='目标达成', approach='靠近中', debut='初见', pb='个人最佳', clear='通关', song='常练的歌', day='纪念日')
# Used until the voice book has a line for the scene, or when its facts are missing.
LINES = dict(play='平常的一次练习，也有自己的一页。', first='第一页写好啦。往后的鼓点，接着往下记。', long='这一拍等了很久，听起来格外清楚。',
             perfect='每一颗音符都落在正中间，真漂亮。', combo='一条连击线从头画到尾，我舍不得合上这页。',
             reunion='前奏响起来的时候，手有没有先想起来？', gold='金色的印章，盖在这里正合适。',
             goal='打上勾啦。这一页我折了个角。', approach='一点一点往前挪，都看得见。',
             debut='第一次见面就敲得这么响！', pb='把旧纪录留在旁边，新的这行更好看了。',
             clear='皇冠挂好了，下次路过再来看看它。', song='这首歌的前奏，我已经能跟着哼了。',
             day='日历翻到这里，想和你一起看一眼。', amended='你留下的这一页，我先好好收着。')


def _gain(d):
    """What the card itself says the best score grew by."""
    if later_gold(d):
        # The original pass and the later grade can have different
        # baselines. Combined endpoints need not be one verified gain.
        return 0
    origin = d.get('before') if d.get('revised_base') else d.get('start_score') or d.get('before')
    return max(0, d['after'] - origin) if d.get('after') and origin else 0


def later_gold(detail):
    """An upgrade keeps the original pass date on the card."""
    return 'gold_at' in detail or 'gold_start' in detail or 'gold_end' in detail


def _one_play(memory):
    """Only an isolated, dated endpoint can tie a score to a particular crown."""
    keys = memory.detail.get('keys', ())
    return (memory.occurred_at is not None and not later_gold(memory.detail)
            and sum(key.startswith('practice/') for key in keys) == 1)


def _titles(memory):
    """Ways to name this moment, each true of this very card. A missing fact leaves an empty place."""
    d, tags, kind = memory.detail, memory.detail.get('tags', ()), memory.kind
    number = lambda text, value: text.format(f'{value:,}') if value else ''
    gain, after, stretch = _gain(d), d.get('after'), d.get('level') == 'stretch'
    later = later_gold(d)
    if kind == 'long':
        days = f"{d['days']} 天" if memory.occurred_at else f"至少 {d['days']} 天"
        crown = {'full_combo': '全连', 'dondaful_combo': '全良'}.get(d.get('crown'))
        what = '达成' if later else crown or ('金合格' if 'gold' in tags else '达成')
        return f"隔了{'' if days.startswith('至') else ' '}{days}，{what}", '终于等到这一天', f'{days}前收下的目标', f'旧目标，{what}'
    if kind in ('gold', 'goal'):
        if later:
            return '从达成到金合格', '后来添上的金色印章'
        near = ('一次次靠近，终于到了', f"至少 {d['steps']} 次往前，到了") if d.get('steps', 0) >= 2 else ()
        if kind == 'gold':
            return *near, '漂亮的金合格', number('金合格，多了 {} 分', gain), '挑战档的金合格' if stretch else '', \
                number('{} 分的金合格', after) if _one_play(memory) else '', '盖上金色的章'
        return *near, '约好的目标，达成', number('{} 分，到了', d.get('aim')), number('打上勾，多了 {} 分', gain), \
            '敲开了挑战档' if stretch else '', '这一行，可以打勾了'
    if kind == 'pb':
        line = next((n for n in (1_000_000, 950_000, 900_000) if d.get('before') and d['before'] < n <= (after or 0)), 0)
        return '再次超越', number('多了 {} 分', gain), f'越过 {line // 10_000} 万分' if line else '', \
            number('新最佳，{} 分', after), '最佳那一行，重写'
    score = after if _one_play(memory) else None
    return dict(
        play=('记下一次练习', '这一天的鼓点'), first=('第一次一起练习',), debut=('一鸣惊人', '第一面就这么响'),
        perfect=('每一拍都是良', '从头到尾，全是良', '彩虹色的皇冠'),
        combo=('从初见到全连',) if 'origin' in tags else (
            '从头连到尾', number('全连，还多了 {} 分', gain if score else None), '一条没断的线', number('{} 分的全连', score)),
        reunion=('久别重逢', f"至少 {d.get('months')} 个月后，又见面" if d.get('months') else '', '老歌，又见面了'),
        approach=('一次次靠近', number('又近一步，还差 {} 分', d.get('gap')), '往目标挪了一步'),
        clear=('通关的这一刻', number('{} 分，通关', score), '皇冠挂上了'))[kind]


def title(memory):
    d, tags = memory.detail, memory.detail.get('tags', ())
    if memory.kind == 'amended':
        return '重新核对的一页'
    if memory.kind == 'day':
        return f"相识 {d['together_days']} 天" if d.get('together_days') else f"相识 {d['years']} 周年"
    if memory.kind == 'song':
        known = ['练习册里的常客', '熟悉的旋律', '常来的老地方', '又选了这张谱', '还是这首'] \
            if d.get('weeks') else ['一点一点往前', f"攒下的 {d['delta']:,} 分", '小步也在走', f"从 {d['before']:,} 分起步"]
        return known[memory.number % len(known)]
    if memory.kind in ('gold', 'goal') and not later_gold(d) and {'first_gold', 'first_goal'} & set(tags):
        return '第一枚金合格' if 'first_gold' in tags else '第一个完成的目标'
    # The number never changes, so neither does the wording, and neighbours start from different places.
    known = _titles(memory)
    return next(filter(None, (known[(memory.number + step) % len(known)] for step in range(len(known)))))


def _voice_facts(kind, d):
    """Facts offered to scene memory_card. Each is present only when this card proves it."""
    tags = d.get('tags', ())
    number = lambda value: f'{value:,}' if value else None
    return {**{name: True for name in RANK if name in (kind, *tags)}, kind: True,
            'delta': number(_gain(d)), 'days': d.get('days') if 'long' in (kind, *tags) else None, 'weeks': d.get('weeks'),
            'months': d.get('months'), 'steps': d.get('steps'),
            'gap': None if 'goal' in tags or 'gold' in tags else number(d.get('gap')),
            'together_days': d.get('together_days'), 'years': d.get('years')}


def quote(memory):
    line = voice.INDEX.get(memory.detail.get('line'))
    if line:
        facts = _voice_facts(memory.kind, memory.detail)
        if all(facts.get(name) for name in line.required):
            said = line.say(facts)
            if said != line.fallback:
                return said
    return LINES[memory.kind]


def _aim(d):
    if d.get('aim'):
        return f"{d['aim']:,} 分"
    return {'clear': '通关', 'full_combo': '全连', 'dondaful_combo': '全良'}.get(d.get('goal_kind'), '')


def _story(memory):
    """(start, change, result), each empty without evidence."""
    d, kind, tags = memory.detail, memory.kind, memory.detail.get('tags', ())
    if kind == 'amended':
        return '', '', '游玩次数有过重置，原来的记录无法确认。'
    if kind == 'day':
        known = [f"{d['practice_days']} 个能确认日期的练习日" if d.get('practice_days') else '',
                 f"{d['charts']} 张谱面" if d.get('charts') else '']
        return (f"{_date(d['start_at'])} · 真希奈开始记录", '',
                '到这天至少记下 ' + '、'.join(filter(None, known)) if any(known) else '')
    if kind == 'song':
        weeks = f"至少 {d['weeks']} 周有练习记录" if d.get('weeks') else ''
        if not d.get('delta'):
            return '', weeks, ''
        steps = f"至少 {d['steps']} 次刷新，共多了 {d['delta']:,} 分"
        return (f"记录里最早的最佳 {d['before']:,} 分", '\n'.join(filter(None, (steps, weeks))),
                f"最近记下的最佳 {d['after']:,} 分")
    start, change, result = '', [], []
    later = later_gold(d)
    previous = date_text(d.get('previous_at'), d.get('previous_start'), d.get('previous_end'))
    if kind == 'reunion':
        start = '上一次记录 · ' + previous
        change.append(f"两次记录至少隔了 {d['months']} 个月")
    elif d.get('start_at'):
        best = f" · 当时最佳 {d['start_score']:,} 分" if d.get('start_score') else ''
        start = f"{_date(d['start_at'])} 收到目标{best}"
    elif 'origin' in tags:
        start = '从还没有游玩记录的那天开始'
    elif 'first_play' in tags:
        start = '第一次打这张谱'
    elif d.get('before'):
        start = f"此前最佳 {d['before']:,} 分"
    if 'first_play' in tags and start != '第一次打这张谱' and _one_play(memory):
        change.append('第一次打这张谱就做到了')
    if d.get('days'):
        change.append(f"从收到目标到达成，至少隔了 {d['days']} 天")
    if d.get('steps', 0) >= 2:
        gap = f"，还差 {d['gap']:,} 分" if d.get('gap') and 'goal' not in tags else ''
        change.append(f"同一目标至少 {d['steps']} 次往前{gap}")
    if d.get('months') and kind != 'reunion':
        change.append(f"离上一次记录（{previous}）至少 {d['months']} 个月")
    after, gain = d.get('after'), _gain(d)
    if not later and gain:
        prefix = f"从修正后的 {d['before']:,} 分起，" if d.get('revised_base') else ''
        change.append(f'{prefix}最佳成绩多了 {gain:,} 分')
    if 'goal' in tags or 'gold' in tags:
        aim = _aim(d)
        level = goal_levels.LABELS.get(d.get('level'), '')
        grade = '金合格' if 'gold' in tags and not later else '达成'
        result.append(f'{level}目标' + (f'「{aim}」' if aim else '') + grade)
    if d.get('crown'):
        if later:
            change.append('这张谱也有了' + CROWNS[d['crown']])
        else:
            result.append('获得' + CROWNS[d['crown']])
    if after and not later:
        result.append(f'个人最佳 {after:,} 分')
    if not result:
        result.append('又记下一次练习' if kind == 'reunion' else '记下一次练习')
    return start, '\n'.join(change), '\n'.join(result)


def card(memory, catalog, frame=''):
    """The keepsake itself. No account, name, number or rank: the same card is safe to share."""
    song = catalog.get(memory.chart) if memory.chart else None
    notes = []
    if memory.chart and song is None:
        notes.append('这张谱面暂时不在曲库里，歌名先不显示')
    d = memory.detail
    if later_gold(d):
        notes.append('后来升为金合格 · ' + date_text(d.get('gold_at'), d.get('gold_start'), d.get('gold_end')))
        if d.get('after'):
            notes.append(f"这页记下的个人最佳 {d['after']:,} 分")
    end = memory.occurred_at or memory.interval_end
    if memory.kind != 'day' and end and memory.recorded_at - end > WEEK:
        notes.append('这一页是后来补上的记录')
    start, change, result = _story(memory)
    return KeepsakeCard(memory.kind, TAGS[memory.kind], title(memory), song.name if song else '',
                        f'{song.difficulty} · {song.stars}★' if song else '',
                        date_text(memory.occurred_at, memory.interval_start, memory.interval_end),
                        start, change, result, tuple(notes), quote(memory), frame)


def frame(conn, player):
    row = conn.execute("SELECT item_id FROM equipped_item WHERE player=? AND slot='frame'", (player,)).fetchone()
    return row[0] if row else ''


def share_card(conn, grant, kind, number, now):
    if kind != '回忆' or number is None:
        return None
    memory = by_number(conn, grant.player_id, number)
    return card(memory, load_catalog(grant._songs, grant.catalog_revision, grant.source), frame(conn, grant.player_id)) if memory else None


# Pages.

def _where(name):
    if name == '收藏':
        return ' AND favorite_at IS NOT NULL', ()
    if name == '重逢':  # a reunion can also be a full combo or a long goal, and is titled as that
        return ' AND detail LIKE ?', (REUNION,)
    kinds = FILTERS[name]
    return ' AND kind IN (' + ','.join(f"'{kind}'" for kind in kinds) + ')' if kinds else '', ()


def attach(conn, grant, state, command, now):
    player = grant.player_id
    outcome = state.get('collection_outcome', '')
    if command.page_name in ('分享', '确认分享', '取消分享'):
        return sharing.attach(conn, grant, command, outcome, now)
    progress = _load(conn, player) or {}
    data = dict(outcome=outcome, pending=bool(progress.get('back')), frame=frame(conn, player))
    if command.page_name in ('回忆卡', '收藏回忆', '取消收藏'):
        memory = by_number(conn, player, command.number)
        data.update(memory=memory, today=False)
        if memory:
            place = (player, memory.sort_at, memory.sort_at, memory.number)
            for name, sign, order in (('newer', '>', 'ASC'), ('older', '<', 'DESC')):
                row = conn.execute(f'SELECT number FROM personal_memory WHERE player=? AND (sort_at{sign}? OR sort_at=? '
                                   f'AND number{sign}?) ORDER BY sort_at {order},number {order} LIMIT 1', place).fetchone()
                data[name] = row[0] if row else None
        return data
    chosen = command.preference or '全部'
    counts = {name: 0 for name in FILTERS}
    for kind, count, favorites, reunions in conn.execute(
            'SELECT kind,COUNT(*),COUNT(favorite_at),SUM(CASE WHEN detail LIKE ? THEN 1 ELSE 0 END) '
            'FROM personal_memory WHERE player=? GROUP BY kind', (REUNION, player)):
        counts['全部'] += count
        counts['收藏'] += favorites
        counts['重逢'] += reunions
        for name, kinds in FILTERS.items():
            counts[name] += count if kind in kinds else 0
    pages = max(1, -(-counts[chosen] // PAGE_SIZE))
    page = min(command.page, pages)
    where, values = _where(chosen)
    rows = conn.execute('SELECT * FROM personal_memory WHERE player=?' + where + ' ORDER BY sort_at DESC,number DESC '
                        'LIMIT ? OFFSET ?', (player, *values, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    data.update(rows=tuple(map(_memory, rows)), counts=counts, filter=chosen, page=page, pages=pages,
                today=on_this_day(conn, player, now) if chosen == '全部' and page == 1 else (), now=now)
    return data


OUTCOMES = {'memory_favorite': '放进收藏啦。', 'memory_first_favorite': '放进收藏啦。固定纪念册也添了「亲手收藏的一页」。',
            'memory_unfavorite': '已移出收藏，这段回忆还在。', 'memory_kept': '这一页已经在收藏里了。',
            'memory_loose': '这一页本来就不在收藏里。', 'memory_tidied': '又整理好了一些更早的记录。',
            'memory_tidy': '翻过一遍了，这次没有新的回忆要收。'}


def _item(memory, catalog):
    c = card(memory, catalog)
    line = (c.result or c.start).replace('\n', ' · ')
    if memory.kind in ('song', 'approach'):
        line = c.change.replace('\n', ' · ')
    return MemoryItem(memory.number, c.title, c.tag, c.song, c.chart, c.date, line, memory.favorite_at is not None, c.kind)


def _ago(memory, now):
    years = datetime.fromtimestamp(now, SHANGHAI).year - datetime.fromtimestamp(memory.occurred_at, SHANGHAI).year
    return '去年的今天' if years == 1 else f'{years} 年前的今天'


def project(data, state, catalog):
    if isinstance(data, ShareScreen):
        return data
    notice = OUTCOMES.get(data['outcome'], '')
    if 'rows' in data:
        return MemoryList(tuple(_item(row, catalog) for row in data['rows']), data['filter'], data['page'], data['pages'],
                          tuple(data['counts'].items()),
                          tuple((_ago(row, data['now']), _item(row, catalog)) for row in data['today']),
                          data['pending'], notice)
    memory = data['memory']
    if not memory:
        return MemoryDetail(0, None, False, notice='')
    return MemoryDetail(memory.number, card(memory, catalog, data['frame']), memory.favorite_at is not None,
                        data['newer'], data['older'], notice)


def hints(conn, grant, state, now):
    today = on_this_day(conn, grant.player_id, now, 1)
    if today:
        yield Hint(60, f'{_ago(today[0], now)}，我们记下了「{title(today[0])}」。', '翻开那一页',
                   f'makina 回忆卡 {today[0].number}')
        return
    recent = latest(conn, grant.player_id, 1)
    # She says an anniversary aloud herself, once. Repeating it below would wear it out.
    if recent and recent[0].kind != 'day' and now - recent[0].recorded_at < WEEK:
        yield Hint(30, f'最近收下的回忆 · 「{title(recent[0])}」', '看看这张卡', f'makina 回忆卡 {recent[0].number}')


def subject(command, state):
    if command.page_name in ('回忆卡', '收藏回忆', '取消收藏'):
        return f'memory/{command.number}' if (state.get('feature') or {}).get('memory') else ''
    if command.page_name == '确认分享':  # the receipt of a card that really went out
        return memories.SHARED if state['feature'].outcome == 'share_ready' else ''
    if command.page_name == '分享':
        return 'preview/' + command.attempt if state['feature'].outcome == 'share_ready' else ''
    return command.preference or '' if command.page_name == '个人回忆' else ''


render, LAYOUTS = views.render, views.LAYOUTS
