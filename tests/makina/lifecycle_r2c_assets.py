"""Independent account-level checks for the third-round simulation."""
from collections import Counter, defaultdict
import json

from taiko_bot.makina import bond_catalog, goal_rewards, memories, shared_experience_query
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.portfolio.acceptance import digest

BOND = (0, 3, 8, 16, 28, 44, 64, 88, 115, 145)
LEVEL = tuple(80 * i + 15 * i * (i - 1) // 2 for i in range(30))


def evidence_after_reentry(db, player):
    """An old play must still verify after its chart receives another recommendation."""
    goals, failures, counts = {}, Counter(), Counter()
    aliases, plays = set(), set()
    for row in db.execute(shared_experience_query._FACTS + '1=1 ORDER BY e.id', (player,)):
        kind = row['kind']
        alias = kind == 'goal' and not goal_rewards.counts(json.loads(row['spec']))
        if alias or kind == 'play':
            detail = json.loads(row['detail'])
            endpoint = digest([row['chart'], row['publication'], detail['previous_observation'],
                               detail['current_observation']])
            if alias:
                # Auto-issued attendance aliases are intentionally suppressed by
                # the album. Require the same endpoints on a verified play.
                aliases.add(endpoint)
                counts['alias'] += 1
                continue
            plays.add(endpoint)
        fact = verify(row, initial=goals.get(row['initial_id']), conn=db)
        if not fact:
            failures[kind] += 1
        elif kind == 'goal':
            goals[row['id']] = fact
        counts[kind] += 1
    assert not failures, ('historical observations no longer verify', failures)
    assert aliases <= plays
    return counts


def unlocks(exp, bond):
    level = sum(exp >= x for x in LEVEL)
    stage = sum(bond >= x for x in BOND)
    gifts = {gift.item: gift.source for gift in bond_catalog.GIFTS
             if (level if gift.track == 'level' else stage) >= gift.level}
    return level, stage, gifts


def ledger_at_visit(db, player, data):
    """Keep purchase and disbursement clocks distinct from the reward's business week."""
    rewards = list(db.execute('SELECT at,exp,sand,bond FROM reward WHERE player=? ORDER BY at', (player,)))
    orders = list(db.execute('SELECT purchased_at,price FROM purchase WHERE player=? ORDER BY purchased_at', (player,)))
    given = list(db.execute("""SELECT acquired_at,item_id,source_reference FROM inventory_entitlement
        WHERE player=? AND (source_reference LIKE 'level/%' OR source_reference LIKE 'bond/%')
        ORDER BY acquired_at""", (player,)))
    exp = sand = bond = spent = paid = bought = 0
    inventory = {}
    for visit in (*data['timeline'], data['final']):
        at = visit.get('at', float('inf'))
        while paid < len(rewards) and rewards[paid][0] <= at:
            _, x, y, z = rewards[paid]
            exp += x
            sand += y
            bond += z
            paid += 1
        while bought < len(orders) and orders[bought][0] <= at:
            spent += orders[bought][1]
            bought += 1
        while len(inventory) < len(given) and given[len(inventory)][0] <= at:
            _, item, source = given[len(inventory)]
            assert item not in inventory
            inventory[item] = source
        level, stage, gifts = unlocks(exp, bond)
        assert inventory == gifts and spent <= sand
        fields = 'exp', 'sand', 'bond', 'level', 'bond_level', 'spent', 'bought', 'gifts'
        assert tuple(visit[key] for key in fields) == (exp, sand, bond, level, stage, spent, bought, len(gifts))
        if visit['nickname']:
            assert stage >= 3
    return dict(rewards=len(rewards), purchases=len(orders), gifts=len(given))


def beyond_cap(db, player):
    """Prove actual album and achievement outcomes on zero-credit chart-weeks.

    Count only cards with an exact practice alias. For an achievement, replay
    chart membership at the stored unlock cursor with and without events from
    zero-credit chart-weeks. Exclude individually unplaced events from neither.
    """
    aliases, families = set(), defaultdict(list)
    query = """SELECT e.id,e.chart,e.kind,e.spec,o.week IS NOT NULL AND o.slot IS NULL AS beyond,
        CASE WHEN e.kind='play' AND o.slot IS NULL THEN e.detail END AS detail
        FROM practice_event e LEFT JOIN weekly_reward_opportunity o ON
            e.player=o.player AND e.chart=o.chart AND e.reward_week=o.week
        WHERE e.player=? AND e.kind<>'gold' ORDER BY e.id"""
    for event, chart, kind, raw, beyond, detail in db.execute(query, (player,)):
        spec = json.loads(raw)
        families[spec.get('behavior_category', spec['category'])].append((event, chart, beyond))
        if kind == 'play' and beyond:
            current = json.loads(detail)['current_observation']
            location = current['source'], current.get('rawChart'), chart, current['record']['stage_cnt']
            aliases.add('practice/' + digest(list(location)))
    cards = Counter()
    for kind, raw in db.execute('SELECT kind,detail FROM personal_memory WHERE player=?', (player,)):
        if aliases.intersection(json.loads(raw).get('keys', ())):
            cards[kind] += 1
    kinds = {'exploration': 'discovery', 'score': 'score_growth', 'replay': 'replay'}
    proved = {}
    for achievement, raw in db.execute('SELECT achievement_id,source_reference FROM achievement_unlock '
                                        'WHERE player=?', (player,)):
        key, count = achievement.rsplit('_', 1)
        if key not in kinds:
            continue
        through = json.loads(raw)['practice_through']
        all_charts, restricted = set(), set()
        for event, chart, beyond in families[kinds[key]]:
            if event > through:
                break
            all_charts.add(chart)
            if not beyond:
                restricted.add(chart)
        assert len(all_charts) >= int(count)
        if len(restricted) < int(count):
            proved[achievement] = [len(all_charts), len(restricted)]
    return dict(cards=cards, achievements=proved)


def album_ranks(db, player, rules):
    """Compare the actual pages, including uncertain dates and charts, with the full-history reference."""
    ranks = dict(memories.practice_memories(db, player, rules, memories.PRACTICE_GOALS))
    for targets, read in ((memories.GOAL_NODES, memories._goal_moments),
                          (memories.CROWN_NODES, memories._crown_moments)):
        groups = read(db, player)
        for key, count in targets.items():
            if len(groups[key]) >= count:
                ranks[key] = memories.milestone(groups[key], count)
    expected = {key: (entry.at, entry.chart, entry.item) for key, entry in ranks.items()}
    days = sorted({(r[0] + 28800) // 86400 for r in db.execute(
        "SELECT occurred_at FROM practice_event WHERE player=? AND kind='play'", (player,))})
    for key, count in memories.DAY_NODES.items():
        if len(days) >= count:
            expected[key] = (None, '', 'day/' + str(days[count - 1] * 86400 - 28800))
    exp = bond = 0
    first = {}
    for week, kind, at, xp, points, tier, raw in db.execute(
            'SELECT week,kind,at,exp,bond,tier,reference FROM reward WHERE player=? ORDER BY at,id', (player,)):
        extra = json.loads(raw)['extra'] if kind == 'WeeklyExtra' else None
        if tier == 5 or extra in memories.EXTRA_NODES:
            key = 'full_week' if tier == 5 else extra
            first[key] = min(week, first.get(key, week))
        exp += xp
        bond += points
        for thresholds, value, gates in ((LEVEL, exp, memories.LEVEL_NODES), (BOND, bond, memories.BOND_NODES)):
            for key, count in gates.items():
                if value >= thresholds[count - 1]:
                    expected.setdefault(key, (None, '', 'day/' + str(at)))
    expected.update({key: (None, '', f'week/{stamp}') for key, stamp in first.items()})
    kinds = set().union(memories.PRACTICE_GOALS, memories.GOAL_NODES, memories.CROWN_NODES,
                        memories.DAY_NODES, memories.EXTRA_NODES, memories.LEVEL_NODES,
                        memories.BOND_NODES, {'full_week'})
    actual = {key: (when, chart, item) for key, when, chart, item in db.execute(
        'SELECT kind,occurred_at,chart,item_id FROM growth_memory WHERE player=?', (player,)) if key in kinds}
    assert actual == expected, {key: (actual.get(key), expected.get(key)) for key in kinds
                                if actual.get(key) != expected.get(key)}
    return len(expected)
