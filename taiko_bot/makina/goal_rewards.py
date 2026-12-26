"""EXP and star sand for reaching a goal, by level and grade.

Price a week's verified facts against its immutable credits. A restored
history can also locate a grade previously paid in another week. A table
belongs to the weeks from its own Monday on; a published table is never edited,
new numbers are a new table. The weekly play tiers are separate and unchanged.
"""
from datetime import datetime
import json

from taiko_bot import goal_levels
from taiko_bot.portfolio.store_queries import ready
from . import evidence, practice_revision
from .goal_catalog import TABLES as CATALOG
from .ledger import credit, encode
from .reward_weeks import SHANGHAI, WEEK, week_start

TABLES = tuple(sorted((int(datetime.fromisoformat(table['starts']).replace(tzinfo=SHANGHAI).timestamp()), table)
                      for table in CATALOG))
KINDS = ('GoalReward', 'WeeklyExtra')
NORMALIZATION = 'goal-grade/1'


def table(week):
    return next((found for start, found in reversed(TABLES) if start <= week), None)


def basic_exploration(spec):
    """The recommendation only asked for a play. Its real direction comes from attendance."""
    return (spec.get('action') or {}).get('kind') == 'explore_chart'


def counts(spec):
    """Goals with a level reward. A replay or a basic exploration is attendance only."""
    if spec.get('origin') == 'self':
        return False
    behavior = spec.get('behavior_category', spec['category'])
    return behavior in ('score_growth', 'specialist', 'crown', 'discovery') and not basic_exploration(spec)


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
    if not evidence.score_consistent(previous, current):
        # A verified perfect crown is sufficient without a score badge.
        return bool((spec.get('predicate') or {}).get('module') == 'crown'
                    and evidence._complete_counters(current) and current['record']['dondaful_combo_cnt'])
    if spec.get('behavior_category', spec['category']) != 'specialist':
        return standing(spec, current)
    if not evidence._complete_counters(current):
        return False
    before = previous['record'].get('high_score') if previous else None
    if type(before) is int and before > 0:
        return current['record']['high_score'] > before
    badge = evidence.goal_measurement(spec, current, 'best_score_rank')
    return badge is not None and badge >= goal_levels.CROWN_BADGES['clear']


def upgraded(spec, previous, current):
    """A new, verified improvement may settle a previously unproved grade.

    A prior numerical standing is not a receipt. Conversely a repeated
    standing must not turn a disputed PB into gold by passage of time.
    """
    if not gold(spec, previous, current):
        return False
    # Compare the previous numbers as a floor even if they had no valid
    # timestamp. A correction or removal of a bad clock alone is no gain.
    prior = {key: value for key, value in previous.items() if key not in ('bestAt', 'scoreConflict')}
    if not standing(spec, prior):
        return True
    before, after = previous['record'], current['record']
    if ((spec.get('predicate') or {}).get('module') == 'crown'
            and not before.get('dondaful_combo_cnt') and after.get('dondaful_combo_cnt')):
        return True
    return bool(after.get('high_score', 0) > (before.get('high_score') or 0)
                and evidence.score_consistent(previous, current))


def confirmed(spec, detail, *, week=None, period=None):
    """Read the grade at its own precision, independently of the week's ordinary pass."""
    if not gold(spec, detail['previous_observation'], detail['current_observation']):
        return False
    if 'gold_clock' not in detail:
        return True
    clock = detail['gold_clock']
    if not clock or week is not None and clock['reward_week'] != week:
        return False
    if period is not None:
        start, end = period
        lower = clock['occurred_at'] or clock['interval_start']
        upper = clock['occurred_at'] or clock['interval_end']
        return lower is not None and upper is not None and start <= lower <= upper < end
    return True


def facts(conn, player, week=None, *, targets=None, check_display=False, after=None, through=None):
    """(event, chart, target, week, level, gold) for every reached goal, oldest first.

    A later play that lifts a reached goal to gold is its own fact, kind 'gold'.
    Shortlist probes only need membership, never chronological settlement order.
    """
    if not ready(conn, 'practice_event'):
        return
    query = "SELECT id,kind,chart,target_id,reward_week,spec,detail,publication FROM practice_event e WHERE player=? " \
            "AND kind IN ('goal','gold') AND " + practice_revision.current()
    args = [player]
    if after is not None:
        query += ' AND id>?'
        args.append(after)
    if through is not None:
        query += ' AND id<=?'
        args.append(through)
    if week is not None:
        query += ' AND reward_week=?'
        args.append(week)
    if targets is not None:
        if not targets:
            return
        query += ' AND target_id IN (' + ','.join('?' for _ in targets) + ')'
        args.extend(targets)
    # Sorting a sparse IN probe by id makes SQLite scan the entire player-id
    # index instead of seeking (player,target_id,kind). Settlement keeps its order.
    rows = conn.execute(query if targets is not None else query + ' ORDER BY id', args)
    for row in rows:
        spec = json.loads(row['spec'])
        if not counts(spec):
            continue
        detail = json.loads(row['detail'])
        if check_display:
            previous, current = detail['previous_observation'], detail['current_observation']
            if (not evidence._complete_counters(current) or current['chart'] != spec['chart']
                    or current['chart'] != row['chart'] or current['player'] != player
                    or current['publication'] != row['publication'] or current['source'] != spec['source']
                    or not evidence._identified(previous) or not evidence._same_player(previous, current)
                    or detail['publication'] != current['publication'] or detail['previous'] != previous['publication']
                    or detail['reward_week'] != row['reward_week']
                    or row['kind'] == 'gold' and not upgraded(spec, previous, current)):
                raise ValueError('incomplete display evidence')
        golden = row['kind'] == 'gold' or confirmed(spec, detail, week=week)
        yield dict(event=row['id'], kind=row['kind'], chart=row['chart'], target=row['target_id'],
                   refines=detail.get('refines'),
                   week=row['reward_week'], level=level(spec), gold=golden,
                   gold_clock=detail.get('gold_clock') if golden else None,
                   training=spec.get('behavior_category', spec['category']) == 'specialist')


def display_facts(conn, player, week=None, *, targets=None):
    """A partial set cannot prove that precisely one level or gold is missing.

    Treat a malformed projection as unknown, never as a zero or as a reason
    to change the stricter transaction/settlement error path.
    """
    try:
        return list(facts(conn, player, week, targets=targets, check_display=True))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        return None


def _paid_elsewhere(conn, player, week, rows):
    """A corrected clock or a reopened goal cannot cash the same grade twice.

    Probe superseded receipts by target and exact entitlement. A different
    goal on the same chart, an unpaid grade or this week's own top-up must
    not suppress a legitimate difference. A payment clipped by its original
    week's cap still consumed that grade.
    """
    targets = sorted({r['target'] for r in rows})
    passes, golds = {}, {}
    for start in range(0, len(targets), 250):
        group = targets[start:start + 250]
        query = """SELECT e.target_id,e.id,e.kind,e.reward_week,(SELECT r.reference FROM reward r
            WHERE r.player=e.player AND r.week=e.reward_week AND r.kind='GoalReward'
              AND r.entitlement='continuous/goal/' || e.chart || '/' || e.id)
            FROM practice_event e WHERE e.player=? AND e.reward_week<>?
            AND e.kind IN ('goal','gold') AND e.target_id IN (""" + ','.join('?' for _ in group) + \
            ') AND NOT (' + practice_revision.current() + ')'
        for target, event, kind, original_week, reference in conn.execute(query, (player, week, *group)):
            if reference:
                paid = json.loads(reference)
                if kind == 'goal' or paid.get('pass_event'):
                    passes[target] = paid.get('pass_event') or event
                elif 'pass_event' not in paid:
                    # Older combined credits name only their gold receipt.
                    # A cap can reduce a full credit to exactly the amount of
                    # an upgrade. Only its original pass can distinguish them.
                    prior = conn.execute("SELECT id,reward_week FROM practice_event WHERE player=? AND target_id=? "
                                         "AND kind='goal' AND id<? ORDER BY id DESC LIMIT 1",
                                         (player, target, event)).fetchone()
                    if prior and prior[1] == original_week:
                        passes[target] = prior[0]
                if paid['grade'] == 'gold':
                    golds[target] = event
    return passes, golds


def _best(rows, levels, paid_gold=(), paid_pass=()):
    """Each chart's most valuable result of the week. Gold after an earlier week's pass adds the difference."""
    passed = {row['target'] for row in rows if row['kind'] == 'goal'}
    best = {}
    for row in rows:
        amounts = levels[row['level']]
        value = amounts['gold' if row['gold'] and row['target'] not in paid_gold else 'pass']
        if row['target'] in paid_pass or (row['kind'] == 'gold' and row['target'] not in passed):
            value -= amounts['pass']
        if value > best.get(row['chart'], (0,))[0]:
            best[row['chart']] = (value, row)
    return best


def _played(conn, player, week):
    # Without ANALYZE SQLite otherwise chooses the new kind index for
    # an empty week and walks *every* play in a long-lived account.
    index = '' if getattr(conn, 'postgres', False) else ' INDEXED BY practice_event_week'
    return conn.execute("SELECT 1 FROM practice_event e" + index +
                        " WHERE player=? AND reward_week=? AND kind='play' AND " +
                        practice_revision.current() + " LIMIT 1",
                        (player, week)).fetchone() is not None


def progress(conn, player, week, rows=None):
    """The very same distinct sets drive settlement and next-step hints."""
    rows = list(facts(conn, player, week)) if rows is None else rows
    played = _played(conn, player, week)
    prior = _played(conn, player, week - WEEK)
    levels = {row['level'] for row in rows}
    gold = {row['chart'] for row in rows if row['gold']}
    reached = {'first_play': played, 'two_weeks': played and prior,
               'three_levels': levels == set(goal_levels.LEVELS), 'three_golds': len(gold) >= 3}
    return dict(levels=levels, gold=gold, played=played, prior=prior,
                reached={name for name, done in reached.items() if done})


def reached_extras(conn, player, week, rows=None):
    return progress(conn, player, week, rows)['reached']


def display_progress(conn, player, week):
    rows = display_facts(conn, player, week)
    return dict(progress(conn, player, week, rows or ()), incomplete=rows is None)


def award(conn, player, now, *, touched=None):
    """Credit the current week and every week this settlement touched."""
    if touched is None:
        from .continuous_history import touched_weeks
        touched = touched_weeks(conn, player, now)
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
        paid_pass, paid_gold = _paid_elsewhere(conn, player, week, rows)
        passes = {row['target']: row['event'] for row in rows if row['kind'] == 'goal'}
        for chart, (value, row) in _best(rows, rules['levels'], paid_gold, paid_pass).items():
            amount = min(value - paid.get(chart, 0), rules['cap'] - total)
            if amount <= 0:
                continue
            grade = 'gold' if row['gold'] and row['target'] not in paid_gold else 'pass'
            reference = dict(chart=chart, event=row['event'], level=row['level'], grade=grade)
            if row['kind'] == 'gold':
                reference['pass_event'] = passes.get(row['target'])
            if row['target'] in paid_pass:
                reference['prior_pass'] = paid_pass[row['target']]
            if row['target'] in paid_gold:
                reference['prior_gold'] = paid_gold[row['target']]
            credit(conn, player, dict(week=week), versions, 'GoalReward',
                   f"continuous/goal/{chart}/{row['event']}", now, '按目标档位和评价记入达成奖励',
                   encode(reference),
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
