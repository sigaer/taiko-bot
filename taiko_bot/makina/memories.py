"""Permanent album entries derived inside the authorized growth transaction."""
from collections import defaultdict
from dataclasses import dataclass
import json

from .evidence import source_time


@dataclass(frozen=True)
class Moment:
    at: int | None = None
    chart: str = ''
    item: str = ''
    earliest: int | float = float('-inf')
    latest: int | float = float('inf')

    def bounds(self):
        return (self.at, self.at) if self.at is not None else (self.earliest, self.latest)


def play_moment(row, behavior, chart):
    if row.get('continuous'):
        return Moment(row['occurred_at'], chart, earliest=row['interval_start'] if row['interval_start'] is not None else float('-inf'),
                      latest=row['interval_end'] if row['interval_end'] is not None else float('inf'))
    # A native last-play clock locates the goal only if the play is isolated.
    # B proves an interval, never one particular play time.
    stamp = source_time(row['occurred_at']) if row['grade'] == 'A' else None
    if stamp and behavior != 'discovery':
        baseline = json.loads(row['baseline'] or '{}')
        observation = json.loads(row['observation'] or '{}')
        before = (baseline.get('record') or {}).get('stage_cnt')
        after = (observation.get('record') or {}).get('stage_cnt')
        if before is None and baseline.get('state') == 'missing' and behavior == 'specialist':
            before = 0
        if type(before) != int or type(after) != int or after - before != 1:
            stamp = None
    if stamp:
        return Moment(int(stamp.timestamp()), chart)
    # A verified week constrains ordering across weeks. Never print these bounds
    # as the date of a play. Narrow B evidence to its verified capture interval.
    week = row['week']
    if row['grade'] == 'B':
        start, end = source_time(row['interval_start']), source_time(row['interval_end'])
        if start and end and start < end:
            return Moment(chart=chart, earliest=int(start.timestamp()), latest=int(end.timestamp()))
    return Moment(chart=chart, earliest=week, latest=week + 7 * 86400 - 1)


def milestone(moments, number=1):
    """Return only context shared by every possible ordering at this rank."""
    bounds = [m.bounds() for m in moments]
    lo = sorted(start for start, _ in bounds)[number - 1]
    hi = sorted(end for _, end in bounds)[number - 1]
    possible = [m for m, (start, end) in zip(moments, bounds) if start <= hi and end >= lo]
    at = lo if lo == hi and any(m.at == lo for m in possible) else None
    charts = {m.chart for m in possible}
    items = {m.item for m in possible}
    return Moment(at, charts.pop() if len(charts) == 1 else '', items.pop() if len(items) == 1 else '', lo, hi)


PRACTICE_GOALS = {'practice': 1, 'score': 1, 'specialist': 1, 'fc': 1, 'df': 1,
                  'explore10': 10, 'explore30': 30, 'explore100': 100, 'week': 1}


def practice_memories(conn, player, rules, needed):
    groups = defaultdict(list)
    charts = defaultdict(list)
    weeks = defaultdict(lambda: defaultdict(list))
    crowns = defaultdict(list)
    for eid, stage in conn.execute('SELECT evidence_id,stage FROM crown_milestone WHERE player=? AND stage>=2', (player,)):
        crowns[eid].append('fc' if stage == 2 else 'df')
    events = conn.execute("""
        SELECT e.id,e.week,e.grade,e.occurred_at,e.interval_start,e.interval_end,m.spec,m.baseline,m.observation
        FROM evidence_event e JOIN mission m ON (m.player,m.week,m.id)=(e.player,e.week,e.mission_id)
        WHERE e.player=? AND e.achieved=1 AND e.grade IN ('A','B')""", (player,))
    from itertools import chain
    from .continuous_history import records
    for row in chain((dict(row) for row in events), records(conn, player)):
        spec = json.loads(row['spec'])
        category, chart = spec.get('category'), spec.get('chart')
        behavior = spec.get('behavior_category', category)
        if not chart or behavior not in rules['categories'] or behavior == 'commission' or category not in (behavior, 'commission'):
            continue
        moment = play_moment(row, behavior, chart)
        groups['practice'].append(moment)
        if row['week'] is not None:
            weeks[row['week']][behavior].append(moment)
        if behavior == 'discovery':
            charts[chart].append(moment)
        elif behavior == 'score_growth':
            groups['score'].append(moment)
        elif behavior == 'specialist':
            groups['specialist'].append(moment)
        for key in [*crowns[row['id']], *row.get('crowns', ())]:
            if row.get('continuous'):
                groups[key].append(moment)
                continue
            field = 'full_combo_cnt' if key == 'fc' else 'dondaful_combo_cnt'
            before = (json.loads(row['baseline'] or '{}').get('record') or {}).get(field)
            # The recorded high-water stage need not have started on this play.
            groups[key].append(moment if before == 0 else Moment(chart=chart))
    discoveries = [milestone(rows) for rows in charts.values()]
    for key in ('explore10', 'explore30', 'explore100'):
        groups[key] = discoveries
    for week in sorted(weeks):
        kinds = weeks[week]
        if len(kinds) >= 4:
            groups['week'] = [milestone([milestone(rows) for rows in kinds.values()], 4)]
            break
    for key in needed:
        number = PRACTICE_GOALS[key]
        if len(groups[key]) >= number:
            yield key, milestone(groups[key], number)


def remember(conn, player, key, moment):
    return conn.execute("""INSERT INTO growth_memory(player,kind,occurred_at,chart,item_id)
        VALUES(?,?,?,?,?) ON CONFLICT(player,kind) DO NOTHING""",
        (player, key, moment.at, moment.chart, moment.item)).rowcount


def remember_equipped(conn, player, at=None):
    row = conn.execute('SELECT item_id FROM equipped_title WHERE player=?', (player,)).fetchone()
    if row:
        # A legacy slot proves previous wear, but neither its first title nor its date.
        return remember(conn, player, 'equip', Moment(at, item=row[0] if at is not None else ''))
    return False


def reconcile(conn, player, counts, rules, *, new_evidence=False):
    stored = {r[0] for r in conn.execute('SELECT kind FROM growth_memory WHERE player=?', (player,))}
    needed = []
    for key, threshold in PRACTICE_GOALS.items():
        family = 'exploration' if key.startswith('explore') else 'variety_week' if key == 'week' else key
        if (key not in stored or new_evidence) and counts.get(family, 0) >= threshold:
            needed.append(key)
    entries = list(practice_memories(conn, player, rules, needed)) if needed else []
    if 'achievement' not in stored:
        rows = conn.execute("""SELECT i.acquired_at,i.item_id,a.legacy_verified FROM inventory_entitlement i
            JOIN achievement_unlock a ON i.player=a.player AND i.source_reference='achievement/' || a.achievement_id
            WHERE i.player=?""", (player,)).fetchall()
        if rows:
            entries.append(('achievement', milestone([Moment(None if legacy else at, item=item)
                                                       for at, item, legacy in rows])))
    if 'purchase' not in stored:
        purchase = conn.execute('SELECT purchased_at,item_id FROM purchase WHERE player=? ORDER BY purchased_at,id LIMIT 1',
                                (player,)).fetchone()
        if purchase:
            entries.append(('purchase', Moment(purchase[0], item=purchase[1])))
    added = []
    for key, moment in entries:
        if key not in stored:
            if remember(conn, player, key, moment):
                added.append(key)
        elif new_evidence and key in PRACTICE_GOALS:
            # Late settlement can locate an earlier play or make its order ambiguous.
            conn.execute("""UPDATE growth_memory SET occurred_at=?,chart=? WHERE player=? AND kind=?
                AND (occurred_at<>? OR (occurred_at IS NULL)<>? OR chart<>?)""",
                (moment.at, moment.chart, player, key, moment.at, moment.at is None, moment.chart))
    return added


def album(conn, player):
    return conn.execute("""SELECT kind,occurred_at,chart,item_id FROM growth_memory WHERE player=?
        ORDER BY occurred_at IS NULL,occurred_at DESC,kind""", (player,)).fetchall()
