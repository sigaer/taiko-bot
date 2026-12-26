"""What the last four weeks verifiably show about a player's choices. Counts and samples, never moods or reasons."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import json

from taiko_bot import goal_levels
from . import goal_rewards, practice_revision
from .chapter_evidence import play_key, specialty
from .reward_weeks import WEEK, week_start

SETTING = 'habits'
WEEKS = 4
# Below this there is a record, but not a habit.
MIN_RECORDS, MIN_WEEKS, MIN_GOALS, MIN_DAYS = 4, 2, 5, 3
REVIEWS = ('回忆', '回忆详情', '共同经历', '个人回忆', '回忆卡', '季度', '周年')
NUMERALS = '零一两三四'


@dataclass(frozen=True, slots=True)
class Habit:
    kind: str       # 'direction' | 'chart' | 'level' | 'review'
    subject: str    # a direction label, chart id or level key
    count: int      # weeks, goals or days that show it
    sample: int     # the records it was read from


@dataclass(frozen=True, slots=True)
class Habits:
    enabled: bool
    records: int = 0
    weeks: int = 0
    items: tuple[Habit, ...] = ()


def enabled(conn, player):
    row = conn.execute('SELECT value FROM makina_setting WHERE player=? AND name=?', (player, SETTING)).fetchone()
    return row is None or row[0] != 'off'


def switch(conn, player, on, now):
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                 'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (player, SETTING, 'on' if on else 'off', now))


def _practice(conn, player, week):
    records, weeks = 0, set()
    directions = defaultdict(lambda: [0, set()])
    charts = defaultdict(lambda: [0, set()])
    levels, reached = Counter(), set()
    seen, labels = set(), {}
    for kind, chart, target, when, at, raw, detail in conn.execute(
            "SELECT kind,chart,target_id,reward_week,occurred_at,spec,"
            "CASE WHEN kind='play' AND occurred_at IS NULL THEN detail END AS detail "
            "FROM practice_event e WHERE player=? AND reward_week>=? AND reward_week<=? AND kind IN ('play','goal') "
            'AND ' + practice_revision.for_player() + ' ORDER BY id',
            (player, week - (WEEKS - 1) * WEEK, week, player)):
        try:
            if kind == 'goal':
                spec = json.loads(raw)
                if goal_rewards.counts(spec) and target not in reached:
                    reached.add(target)
                    levels[goal_rewards.level(spec)] += 1
                continue
            key = play_key(chart, at, detail)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if key in seen:
            continue
        seen.add(key)
        # As in chapters, many verified plays may share the same contract.
        if raw not in labels:
            labels[raw] = specialty(raw)
        label = labels[raw]
        records += 1
        weeks.add(when)
        for found, name in ((directions, label), (charts, chart)):
            if name:
                found[name][0] += 1
                found[name][1].add(when)
    return records, len(weeks), directions, charts, levels


def read(conn, player, now):
    """A bounded read of four reward weeks. Nothing is stored, so turning it off leaves nothing behind."""
    if not enabled(conn, player):
        return Habits(False)
    week = week_start(now)
    records, weeks, directions, charts, levels = _practice(conn, player, week)
    items = []
    if records >= MIN_RECORDS and weeks >= MIN_WEEKS:
        def best(found, least):
            rows = [(len(when), count, name) for name, (count, when) in found.items()
                    if len(when) >= least and count >= 3]
            return max(rows, default=None)
        for kind, row in (('direction', best(directions, 2)), ('chart', best(charts, 3))):
            if row:
                items.append(Habit(kind, row[2], row[0], row[1]))
    total = sum(levels.values())
    if total >= MIN_GOALS:
        level, count = max(levels.items(), key=lambda pair: (pair[1], pair[0]))
        if count * 5 >= total * 3:
            items.append(Habit('level', level, count, total))
    visits = [stamp for stamp, in conn.execute(
        "SELECT delivered_at FROM makina_visit WHERE player=? AND kind='visit' AND delivered_at>=? AND delivered_at<=? "
        'AND page IN (' + ','.join('?' for _ in REVIEWS) + ')', (player, week - (WEEKS - 1) * WEEK, now, *REVIEWS))]
    days = {(stamp + 8 * 3600) // 86400 for stamp in visits}
    if len(days) >= MIN_DAYS:
        items.append(Habit('review', '', len(days), len(visits)))
    return Habits(True, records, weeks, tuple(items))


def describe(item, catalog):
    """(sentence, what it was read from), or None when the chart has no public name."""
    if item.kind == 'direction':
        return f'最近四周里有{NUMERALS[item.count]}周练过{item.subject}专项', f'{item.sample} 条专项练习记录'
    if item.kind == 'chart':
        song = catalog.get(item.subject)
        return (f'最近四周里有{NUMERALS[item.count]}周都练过《{song.name}》', f'{item.sample} 条这张谱的记录') if song else None
    if item.kind == 'level':
        return (f'最近四周达成的 {item.sample} 项目标里，有 {item.count} 项是{goal_levels.LABELS[item.subject]}档',
                f'{item.sample} 项达成的目标')
    # A delivered album page can be empty. It proves a page opening, never what the player read.
    return f'最近四周有 {item.count} 天打开过回忆类页面', f'{item.sample} 次页面打开记录'


def mention(conn, player, now, catalog):
    """One sentence for the home page or a greeting. Empty without enough evidence, or when turned off."""
    return next((line[0] for item in read(conn, player, now).items if (line := describe(item, catalog))), '')
