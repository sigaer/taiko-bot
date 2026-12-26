"""Permanent album entries derived inside the authorized growth transaction."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
import json

from taiko_bot.portfolio.store_queries import ready as has_table
from . import goal_rewards, practice_revision
from .evidence import source_time
from .release_calendar import anniversary
from .reward_weeks import SHANGHAI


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


def _practice_reached(counts, key):
    family = 'exploration' if key.startswith('explore') else 'variety_week' if key == 'week' else key
    return counts.get(family, 0) >= PRACTICE_GOALS[key]


def practice_memories(conn, player, rules, needed, *, after=None, weeks=None, earlier_than=None):
    groups = defaultdict(list)
    charts = defaultdict(list)
    directions = defaultdict(lambda: defaultdict(list))
    crowns = defaultdict(list)
    for eid, stage in conn.execute('SELECT evidence_id,stage FROM crown_milestone WHERE player=? AND stage>=2', (player,)):
        crowns[eid].append('fc' if stage == 2 else 'df')
    events = conn.execute("""
        SELECT e.id,e.week,e.grade,e.occurred_at,e.interval_start,e.interval_end,m.spec,m.baseline,m.observation
        FROM evidence_event e JOIN mission m ON (m.player,m.week,m.id)=(e.player,e.week,e.mission_id)
        WHERE e.player=? AND e.achieved=1 AND e.grade IN ('A','B')""", (player,))
    from itertools import chain
    from .continuous_history import records
    history = records(conn, player, after=after, weeks=weeks, earlier_than=earlier_than, with_references=False)
    for row in chain((dict(row) for row in events), history):
        spec = row['parsed_spec'] if row.get('continuous') else json.loads(row['spec'])
        category, chart = spec.get('category'), spec.get('chart')
        behavior = spec.get('behavior_category', category)
        if not chart or behavior not in rules['categories'] or behavior == 'commission' or category not in (behavior, 'commission'):
            continue
        moment = play_moment(row, behavior, chart)
        if not row.get('continuous') or row['kind'] == 'play':
            groups['practice'].append(moment)
        if row['week'] is not None:
            directions[row['week']][behavior].append(moment)
        if behavior == 'discovery':
            charts[chart].append(moment)
        elif behavior == 'score_growth':
            groups['score'].append(moment)
        elif behavior == 'specialist':
            groups['specialist'].append(moment)
        for key in [*crowns.get(row['id'], ()), *row.get('crowns', ())]:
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
    for week in sorted(directions):
        kinds = directions[week]
        if len(kinds) >= 4:
            groups['week'] = [milestone([milestone(rows) for rows in kinds.values()], 4)]
            break
    for key in needed:
        number = PRACTICE_GOALS[key]
        if len(groups[key]) >= number:
            yield key, milestone(groups[key], number)


def remember(conn, player, key, moment):
    if key in ('long', 'debut', 'reunion', 'checklist', *EXTRA_NODES) and conn.execute(
            'UPDATE growth_memory SET kind=?,occurred_at=?,chart=?,item_id=? WHERE player=? AND kind=?',
            (key, moment.at, moment.chart, moment.item, player, key + '-pending')).rowcount:
        return False
    return conn.execute("""INSERT INTO growth_memory(player,kind,occurred_at,chart,item_id)
        VALUES(?,?,?,?,?) ON CONFLICT(player,kind) DO NOTHING""",
        (player, key, moment.at, moment.chart, moment.item)).rowcount


SHARED = 'shared'


def record_share(conn, player, at):
    """The transport receipt owns this date. A retry can arrive out of order."""
    conn.execute("""INSERT INTO growth_memory(player,kind,occurred_at,chart,item_id)
        VALUES(?,'share',?,'','') ON CONFLICT(player,kind) DO UPDATE SET occurred_at=excluded.occurred_at
        WHERE growth_memory.occurred_at IS NULL OR excluded.occurred_at<growth_memory.occurred_at""",
                 (player, at))


def _first_share(conn, player):
    """Recover earlier writers' confirmed shares once on album initialization."""
    return conn.execute(
        "SELECT MIN(delivered_at) FROM makina_visit WHERE player=? AND kind IN ('visit','unidentified') "
        "AND page='确认分享' AND subject=?", (player, SHARED)).fetchone()[0]


def remember_equipped(conn, player, at=None):
    row = conn.execute('SELECT item_id FROM equipped_title WHERE player=?', (player,)).fetchone()
    if row:
        # A legacy slot proves previous wear, but neither its first title nor its date.
        return remember(conn, player, 'equip', Moment(at, item=row[0] if at is not None else ''))
    return False


def late(conn, player):
    """Whether the newest batch of facts could precede anything known before it.

    A play dated after the previous settlement can never move an earlier first,
    tenth or hundredth, so the ordinary settlement skips the full replay.
    """
    if not has_table(conn, 'practice_event'):
        return True
    newest = conn.execute('SELECT MAX(observed_at) FROM practice_event WHERE player=?', (player,)).fetchone()[0]
    if newest is None:
        return True
    prior = conn.execute('SELECT MAX(observed_at) FROM practice_event WHERE player=? AND observed_at<?',
                         (player, newest)).fetchone()[0]
    if prior is None:
        return True
    from .continuous_history import news
    return any(start is None or start < prior for start, _ in news(conn, player, newest))


def _align_pages(conn, player, counts, stored, window):
    """Keep a page and its gift when a correction disproves its last witness.

    A future verified score or grade supplies the page's new date and chart
    in this same transaction. No second unlock or payment is emitted.
    """
    restored = False
    eligible = {key: _practice_reached(counts, key) for key in PRACTICE_GOALS}
    eligible.update(gold=counts.get('gold_pass', 0) >= 1, stretch=counts.get('stretch_pass', 0) >= 1,
                    gold10=counts.get('gold_pass', 0) >= 10, clear=counts.get('clear', 0) >= 1,
                    fc10=counts.get('fc', 0) >= 10)
    if window:
        eligible['goal'] = window.progress['has_goal']
        eligible['familiar'] = bool(window.progress['familiar'])
        eligible.update({key: len(window.progress['days']) >= n for key, n in DAY_NODES.items()})
    elif 'goal-pending' in stored:
        eligible['goal'] = any(f['kind'] == 'goal' for f in goal_rewards.facts(conn, player))
    for key, reached in eligible.items():
        pending = key + '-pending'
        if reached:
            if pending not in stored:
                continue
            before, after = pending, key
            restored = True
        elif window and window.repaired and key in stored:
            before, after = key, pending
            window.bounds.pop(key, None)
        else:
            continue
        conn.execute('UPDATE growth_memory SET kind=? WHERE player=? AND kind=?', (after, player, before))
        stored.remove(before)
        stored.add(after)
    return restored


def _first_practices(conn, player, rules, needed, window):
    # An omitted fact starts at or after the cutoff. It cannot contribute
    # to a first whose latest possible instant is strictly earlier. Keep
    # ties, overlapping intervals and unknown starts in the ordinary rank
    # calculation. Fall back if any requested first is missing or unbounded.
    after = window.since(needed) if window else None
    if after is None and window and all(k in ('practice', 'score', 'specialist') for k in needed):
        before = window.first_window_end()
        if before is not None:
            subset = list(practice_memories(conn, player, rules, needed, earlier_than=before))
            if len(subset) == len(needed) and all(m.bounds()[1] < before for _, m in subset):
                return subset
    return practice_memories(conn, player, rules, needed, after=after)


def reconcile(conn, player, counts, rules, *, new_evidence=False, window=None):
    new_evidence = window is None and new_evidence and late(conn, player)
    stored = {r[0] for r in conn.execute('SELECT kind FROM growth_memory WHERE player=?', (player,))}
    if _align_pages(conn, player, counts, stored, window):
        new_evidence = True
    needed = []
    for key in PRACTICE_GOALS:
        if (key not in stored or new_evidence or window and window.changed(key)) and _practice_reached(counts, key):
            needed.append(key)
    ranked = []
    ranks = [k for k in needed if k == 'week' or k.startswith('explore')]
    if window and ranks:
        weeks = window.rank_weeks(ranks)
        if weeks is not None:
            subset = list(practice_memories(conn, player, rules, ranks, weeks=weeks))
            if len(subset) == len(ranks):
                ranked = subset
                needed = [k for k in needed if k not in ranks]
    entries = []
    if needed:
        entries.extend(_first_practices(conn, player, rules, needed, window))
    entries.extend(ranked)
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
        if window and key in PRACTICE_GOALS:
            window.include(key, moment)
        if key not in stored:
            if remember(conn, player, key, moment):
                added.append(key)
        elif key in PRACTICE_GOALS:
            # Late settlement can locate an earlier play or make its order ambiguous.
            conn.execute("""UPDATE growth_memory SET occurred_at=?,chart=? WHERE player=? AND kind=?
                AND (occurred_at<>? OR (occurred_at IS NULL)<>? OR chart<>?)""",
                (moment.at, moment.chart, player, key, moment.at, moment.at is None, moment.chart))
    return added


GOAL_NODES = {'goal': 1, 'gold': 1, 'stretch': 1, 'gold10': 10}
CROWN_NODES = {'clear': 1, 'fc10': 10}
EXTRA_NODES = {'three_levels': 'three_levels', 'three_golds': 'three_golds', 'two_weeks': 'two_weeks'}
DAY_NODES = {'days10': 10, 'days30': 30, 'days100': 100}
MET_NODES = {'met30': 30, 'met100': 100}
YEAR_NODES = {'year1': 1, 'year2': 2, 'year3': 3}
LEVEL_NODES = {'level10': 10, 'level20': 20, 'level30': 30}
BOND_NODES = {'bond3': 3, 'bond5': 5, 'bond10': 10}
# Whole Shanghai calendar days. The offset has been fixed since 1991.
DAY_NUMBER = '(COALESCE(occurred_at,interval_start)+28800)/86400'
SAME_DAY = ('(occurred_at IS NOT NULL OR (interval_start IS NOT NULL AND interval_end IS NOT NULL '
            'AND (interval_start+28800)/86400=(interval_end+28800)/86400))')


def midnight(day):
    return int(datetime.combine(day, datetime.min.time(), SHANGHAI).timestamp())


def on_day(stamp, chart=''):
    """A known calendar day without a known time of day."""
    return Moment(chart=chart, item=f'day/{stamp}')


def _goal_moments(conn, player):
    clocks = {row['id']: play_moment(dict(row, continuous=True), '', row['chart']) for row in conn.execute(
        "SELECT id,chart,occurred_at,interval_start,interval_end FROM practice_event "
        "WHERE player=? AND kind IN ('goal','gold')", (player,))}
    goals, stretches, golds = [], [], defaultdict(list)
    for fact in goal_rewards.facts(conn, player):
        moment = clocks[fact['event']]
        if fact['kind'] == 'goal':
            goals.append(moment)
            if fact['level'] == 'stretch':
                stretches.append(moment)
        if fact['gold']:
            clock = fact.get('gold_clock')
            if clock:
                moment = play_moment(dict(clock, continuous=True), '', fact['chart'])
            golds[fact['target']].append(moment)
    first_golds = [milestone(rows) for rows in golds.values()]
    return dict(goal=goals, stretch=stretches, gold=first_golds, gold10=first_golds)


def _crown_moments(conn, player):
    from .continuous_history import records
    charts = {1: defaultdict(list), 2: defaultdict(list)}
    # The old weekly crown record proves the stage, not which play started it.
    for chart, stage in conn.execute('SELECT chart,stage FROM crown_milestone WHERE player=? AND stage<3', (player,)):
        charts[stage][chart].append(Moment(chart=chart))
    for row in records(conn, player, crowns_only=True, with_references=False):
        for stage in row['crown_stages']:
            if stage in charts:
                chart = row['parsed_spec']['chart']
                charts[stage][chart].append(play_moment(row, '', chart))
    return dict(clear=[milestone(rows) for rows in charts[1].values()],
                fc10=[milestone(rows) for rows in charts[2].values()])


def _calendar_nodes(conn, player, missing, now, window=None, met=None):
    today = datetime.fromtimestamp(now, SHANGHAI).date()
    if met is None:
        from . import chapters
        origin = chapters.origin(conn, player, now)
        if not origin:
            return
        met = origin.at
    start = datetime.fromtimestamp(met, SHANGHAI).date()
    due = {key: start + timedelta(days=n) for key, n in MET_NODES.items()}
    due.update({key: anniversary(start, n) for key, n in YEAR_NODES.items()})
    for key, day in due.items():
        if day <= today:
            yield key, on_day(midnight(day))
    if window:
        days = window.progress['days']
        for key, n in DAY_NODES.items():
            if len(days) >= n:
                yield key, on_day(days[n - 1] * 86400 - 28800)
        return
    wanted = {key: n for key, n in DAY_NODES.items() if key in missing}
    if wanted:
        days = conn.execute(f"""SELECT {DAY_NUMBER} FROM practice_event e WHERE player=? AND kind='play' AND {SAME_DAY}
            AND {practice_revision.current()}
            GROUP BY {DAY_NUMBER} ORDER BY {DAY_NUMBER} LIMIT ?""", (player, max(wanted.values()))).fetchall()
        for key, n in wanted.items():
            if len(days) >= n:
                yield key, on_day(days[n - 1][0] * 86400 - 28800)


def _reward_nodes(conn, player, missing, counts, now, rules, window, stored):
    if window:
        for key, week in window.progress['first_weeks'].items():
            # A paid weekly bonus survives. Its page may only name a week
            # whose witnesses still stand after the source was restored.
            if key in EXTRA_NODES and (window.repaired or key + '-pending' in stored
                                       or key in stored and stored[key] != f'week/{week}'):
                weeks = conn.execute("SELECT week FROM reward WHERE player=? AND kind='WeeklyExtra' "
                                     "AND entitlement=? ORDER BY week", (player, 'continuous/weekly/' + key))
                week = next((w for w, in weeks if key in goal_rewards.reached_extras(conn, player, w)), None)
                if week is None:
                    if key in stored:
                        conn.execute('UPDATE growth_memory SET kind=? WHERE player=? AND kind=?',
                                     (key + '-pending', player, key))
                    continue
            yield key, Moment(item=f'week/{week}')
    elif missing & set(EXTRA_NODES):
        weeks = dict(conn.execute("SELECT entitlement,MIN(week) FROM reward WHERE player=? AND kind='WeeklyExtra' "
                                  'GROUP BY entitlement', (player,)))
        for key, name in EXTRA_NODES.items():
            week = weeks.get('continuous/weekly/' + name)
            if key in missing and week is not None:
                yield key, Moment(item=f'week/{week}')
    if window is None and 'full_week' in missing:
        week = conn.execute('SELECT MIN(week) FROM reward WHERE player=? AND tier=5', (player,)).fetchone()[0]
        if week is not None:
            yield 'full_week', Moment(item=f'week/{week}')
    reached = {key for nodes, name in ((LEVEL_NODES, 'makina_level'), (BOND_NODES, 'bond_level'))
               for key, n in nodes.items() if key in missing and counts.get(name, 0) >= n}
    if reached:
        from .views import level_progress
        before = conn.execute('SELECT COALESCE(SUM(exp),0) AS exp,COALESCE(SUM(bond),0) AS bond FROM reward '
                              'WHERE player=? AND at<?', (player, now)).fetchone()
        levels = level_progress(dict(exp=before['exp'], bond=before['bond']), rules)
        for key in sorted(reached):
            prior, n = ((levels['level'], LEVEL_NODES[key]) if key in LEVEL_NODES
                        else (levels['bond_level'], BOND_NODES[key]))
            # Reached by the rewards booked just now, or at some earlier, unrecorded moment.
            yield key, on_day(now) if prior < n else Moment()


def finished_list(conn, player):
    """When the last song of the current list was first played after joining it, or None while one has no proven play."""
    from .checklist_completion import bounds
    span = bounds(conn, player)
    if span is None:
        return None
    if span[0] == span[1]:
        # Preserve the original day/<source clock> key. This memory
        # still displays only a day and sets no occurred_at.
        return on_day(span[0])
    lower, upper = (datetime.fromtimestamp(t, SHANGHAI).date() for t in span)
    return on_day(midnight(lower)) if lower == upper else Moment()


def withdraw_milestones(conn, player, chart, detail):
    """These pages depend on a particular event, not an achievement count."""
    kind = detail['corrected']
    if kind not in ('play', 'goal', 'gold'):
        return
    start, end = detail.get('interval_start'), detail.get('interval_end')
    keys = ('reunion', 'debut') if kind == 'play' else ('long',)
    for key in keys:
        conn.execute("""UPDATE growth_memory SET kind=? WHERE player=? AND chart=? AND kind=?
                        AND (occurred_at IS NULL OR occurred_at BETWEEN ? AND ?)""",
                     (key + '-pending', player, chart, key, start, end))
    if kind == 'play' and start and conn.execute(
            'SELECT 1 FROM practice_checklist WHERE player=? AND chart=? AND added_at<=?',
            (player, chart, start)).fetchone():
        # Preserve an earlier completed list. The current list will be
        # checked again by _product_nodes against only the surviving plays.
        day = (start + 28800) // 86400 * 86400 - 28800
        conn.execute("""UPDATE growth_memory SET kind='checklist-pending'
                        WHERE player=? AND kind='checklist' AND (item_id='' OR item_id>=?)""",
                     (player, f'day/{day}'))


def _product_nodes(conn, player, missing, now):
    for key, kind in (('letter', 'week'), ('season', 'season')):
        if key in missing:
            at = conn.execute('SELECT MIN(created_at) FROM makina_review WHERE player=? AND kind=?',
                              (player, kind)).fetchone()[0]
            if at is not None:
                yield key, Moment(at)
    if 'checklist' in missing:
        moment = finished_list(conn, player)
        if moment:
            yield 'checklist', moment
    if 'wear' in missing and conn.execute('SELECT 1 FROM equipped_item WHERE player=? LIMIT 1', (player,)).fetchone():
        yield 'wear', Moment()
    if 'favorite' in missing:
        row = conn.execute('SELECT favorite_at,chart FROM personal_memory WHERE player=? AND favorite_at IS NOT NULL '
                           'ORDER BY favorite_at LIMIT 1', (player,)).fetchone()
        if row:
            yield 'favorite', Moment(row[0], row[1])


def nodes(conn, player, counts, now, rules, *, new_evidence=False, milestones=None, window=None, product_only=False,
          met=None):
    """Fixed pages come from verified facts, independently of which cards fit in the album."""
    from .memory_projection import ENTRIES
    stored = dict(conn.execute('SELECT kind,item_id FROM growth_memory WHERE player=?', (player,)))
    missing = set(ENTRIES) - stored.keys()
    if product_only:
        return [key for key, moment in _product_nodes(conn, player, missing, now)
                if remember(conn, player, key, moment)]
    if not window or window.raw is None:
        if at := _first_share(conn, player):
            record_share(conn, player, at)
    revisit = window is None and new_evidence and late(conn, player)
    reached = {key for key, name in (('gold', 'gold_pass'), ('stretch', 'stretch_pass'), ('gold10', 'gold_pass'))
               if counts.get(name, 0) >= GOAL_NODES[key]}
    if (window.progress['has_goal'] if window else
            conn.execute("SELECT 1 FROM practice_event e WHERE player=? AND kind='goal' AND "
                         + practice_revision.current() + " LIMIT 1", (player,)).fetchone()):
        reached.add('goal')
    reached |= {key for key, name in (('clear', 'clear'), ('fc10', 'fc')) if counts.get(name, 0) >= CROWN_NODES[key]}
    entries = []
    for targets, read in ((GOAL_NODES, _goal_moments), (CROWN_NODES, _crown_moments)):
        keys = [key for key in targets if key in reached and (key in missing or revisit or window and window.changed(key))]
        if keys:
            groups = read(conn, player)
            entries += [(key, milestone(groups[key], targets[key])) for key in keys if len(groups[key]) >= targets[key]]
    if window:
        for key, moment in entries:
            window.include(key, moment)
    entries.extend((key, moment) for key, moment in (milestones or {}).items() if key in missing)
    if window and window.progress['familiar']:
        entries.append(('familiar', Moment(chart=window.progress['familiar'])))
    entries += [*_calendar_nodes(conn, player, missing, now, window, met),
                *_reward_nodes(conn, player, missing, counts, now, rules, window, stored),
                *_product_nodes(conn, player, missing, now)]
    added = []
    for key, moment in entries:
        if key in missing:
            if remember(conn, player, key, moment):
                added.append(key)
        elif key in DAY_NODES or key in MET_NODES or key in YEAR_NODES or key in EXTRA_NODES or key == 'full_week':
            if stored[key] != moment.item:
                conn.execute('UPDATE growth_memory SET item_id=? WHERE player=? AND kind=?', (moment.item, player, key))
        else:
            conn.execute("""UPDATE growth_memory SET occurred_at=?,chart=? WHERE player=? AND kind=?
                AND (occurred_at<>? OR (occurred_at IS NULL)<>? OR chart<>?)""",
                (moment.at, moment.chart, player, key, moment.at, moment.at is None, moment.chart))
    return added


def album(conn, player):
    return conn.execute("""SELECT kind,occurred_at,chart,item_id FROM growth_memory WHERE player=?
        ORDER BY occurred_at IS NULL,occurred_at DESC,kind""", (player,)).fetchall()
