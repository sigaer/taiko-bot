"""EXP and star sand for reaching a goal, by level and grade.

Everything here is derived from the immutable practice facts of one reward
week, so settling twice, or late, credits only what is still missing. A table
belongs to the weeks from its own Monday on; a published table is never edited,
new numbers are a new table. The weekly play tiers are separate and unchanged.
"""
from datetime import datetime
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.store_queries import ready
from . import evidence
from .goal_catalog import TABLES as CATALOG
from .ledger import credit, encode
from .reward_weeks import SHANGHAI, WEEK, week_start

TABLES = tuple(sorted((int(datetime.fromisoformat(table['starts']).replace(tzinfo=SHANGHAI).timestamp()), table)
                      for table in CATALOG))
KINDS = ('GoalReward', 'WeeklyExtra')
NORMALIZATION = 'goal-grade/1'


def table(week):
    return next((found for start, found in reversed(TABLES) if start <= week), None)


def counts(spec):
    """Goals with a level reward. A replay or a basic exploration is attendance only."""
    behavior = spec.get('behavior_category', spec['category'])
    return behavior in ('score_growth', 'specialist', 'crown', 'discovery') and (
        spec.get('action') or {}).get('kind') != 'explore_chart'


def level(spec):
    if spec['category'] in ('discovery', 'replay'):
        return 'daily'
    return goal_levels.level(spec.get('action') or {})


def standing(spec, item):
    """Whether a verified observation stands on the gold line. A training goal has no standing line."""
    return bool(item) and evidence._complete_counters(item) and on_line(spec, item)


def on_line(spec, item):
    """The same line read from any current score, with or without a Makina identity."""
    record, predicate = item['record'], spec.get('predicate') or {}
    behavior = spec.get('behavior_category', spec['category'])
    module, kind = predicate.get('module'), predicate.get('kind')
    if behavior == 'discovery' or module == 'crown':
        if kind == 'dondaful_combo':
            return True
        badge = evidence.goal_measurement(spec, item, 'best_score_rank')
        crown = 'full_combo' if kind == 'full_combo' else 'clear'
        return ((record.get('dondaful_combo_cnt') or 0) > 0 or (record.get(crown + '_cnt') or 0) > 0
                and badge is not None and badge >= goal_levels.CROWN_BADGES[crown])
    if module in ('pb', 'flag'):
        line = goal_levels.gold_score(spec.get('action') or {})
        score = evidence.goal_measurement(spec, item, 'high_score')
        return line is not None and score is not None and score >= line
    return False


def gold(spec, previous, current):
    """Whether the play between two observations earns gold on a goal it has reached."""
    if not counts(spec):
        return False
    if spec.get('behavior_category', spec['category']) != 'specialist':
        return standing(spec, current)
    if not evidence._complete_counters(current):
        return False
    before = previous['record'].get('high_score') if previous else None
    if type(before) is int and before > 0:
        return current['record']['high_score'] > before
    badge = evidence.goal_measurement(spec, current, 'best_score_rank')
    return badge is not None and badge >= goal_levels.CROWN_BADGES['clear']


def facts(conn, player, week=None):
    """(event, chart, target, week, level, gold) for every reached goal, oldest first.

    A later play that lifts a reached goal to gold is its own fact, kind 'gold'.
    """
    if not ready(conn, 'practice_event'):
        return
    query = "SELECT id,kind,chart,target_id,reward_week,spec,detail FROM practice_event WHERE player=? " \
            "AND kind IN ('goal','gold')"
    rows = conn.execute(query + ('' if week is None else ' AND reward_week=?') + ' ORDER BY id',
                        (player,) if week is None else (player, week))
    for row in rows:
        spec = json.loads(row['spec'])
        if not counts(spec):
            continue
        detail = json.loads(row['detail'])
        golden = row['kind'] == 'gold' or gold(spec, detail['previous_observation'], detail['current_observation'])
        yield dict(event=row['id'], kind=row['kind'], chart=row['chart'], target=row['target_id'],
                   week=row['reward_week'], level=level(spec), gold=golden)


def golden_targets(conn, player):
    return {fact['target'] for fact in facts(conn, player) if fact['gold']}


def _best(rows, levels):
    """Each chart's most valuable result of the week. Gold after an earlier week's pass adds the difference."""
    passed = {row['target'] for row in rows if row['kind'] == 'goal'}
    best = {}
    for row in rows:
        amounts = levels[row['level']]
        value = amounts['gold' if row['gold'] else 'pass']
        if row['kind'] == 'gold' and row['target'] not in passed:
            value -= amounts['pass']
        if value > best.get(row['chart'], (0,))[0]:
            best[row['chart']] = (value, row)
    return best


def _played(conn, player, week):
    return conn.execute("SELECT 1 FROM practice_event WHERE player=? AND reward_week=? AND kind='play' LIMIT 1",
                        (player, week)).fetchone() is not None


def reached_extras(conn, player, week, rows=None):
    rows = list(facts(conn, player, week)) if rows is None else rows
    played = _played(conn, player, week)
    reached = {'first_play': played, 'two_weeks': played and _played(conn, player, week - WEEK),
               'three_levels': {row['level'] for row in rows} == set(goal_levels.LEVELS),
               'three_golds': len({row['chart'] for row in rows if row['gold']}) >= 3}
    return {name for name, done in reached.items() if done}


def award(conn, player, now):
    """Credit the current week and every week this settlement touched."""
    touched = {row[0] for row in conn.execute(
        'SELECT DISTINCT reward_week FROM practice_event WHERE player=? AND observed_at=? '
        'AND reward_week IS NOT NULL', (player, now))}
    # A late play can also complete the following week's pair of weeks.
    for week in sorted(touched | {week + WEEK for week in touched} | {week_start(now)}):
        rules = table(week)
        if rules is None or not conn.execute('SELECT 1 FROM weekly_reward_budget WHERE player=? AND week=?',
                                             (player, week)).fetchone():
            continue
        rows = list(facts(conn, player, week))
        versions = dict(version=rules['version'], normalization_version=NORMALIZATION)
        paid, total = {}, 0
        for amount, reference in conn.execute(
                "SELECT exp,reference FROM reward WHERE player=? AND week=? AND kind='GoalReward'", (player, week)):
            chart = json.loads(reference)['chart']
            paid[chart] = paid.get(chart, 0) + amount
            total += amount
        for chart, (value, row) in _best(rows, rules['levels']).items():
            amount = min(value - paid.get(chart, 0), rules['cap'] - total)
            if amount <= 0:
                continue
            grade = 'gold' if row['gold'] else 'pass'
            credit(conn, player, dict(week=week), versions, 'GoalReward',
                   f"continuous/goal/{chart}/{row['event']}", now, '按目标档位和评价记入达成奖励',
                   encode(dict(chart=chart, event=row['event'], level=row['level'], grade=grade)),
                   exp=amount, sand=amount)
            total += amount
        reached = reached_extras(conn, player, week, rows)
        for name, _, _, amount in rules['extras']:
            if name in reached:
                credit(conn, player, dict(week=week), versions, 'WeeklyExtra', 'continuous/weekly/' + name, now,
                       '本周加成条件已达成', encode(dict(extra=name)), exp=amount, sand=amount)


def summary(conn, player, week):
    """The week's goal bonus for the weekly page; None before the first table."""
    rules = table(week)
    if rules is None:
        return None
    paid = dict(conn.execute('SELECT entitlement,exp FROM reward WHERE player=? AND week=? AND kind IN (?,?)',
                             (player, week, *KINDS)))
    return dict(rules=rules, earned=sum(amount for key, amount in paid.items() if key.startswith('continuous/goal/')),
                extras={key.removeprefix('continuous/weekly/') for key in paid if key.startswith('continuous/weekly/')})
