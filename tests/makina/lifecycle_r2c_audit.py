"""Cross-check R2c simulations against actual facts, not their read models."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lifecycle_r2c import ANCHOR, GOODS, PLAYERS, SELF_ONLY, WEEK, isolated
from lifecycle_r2c_assets import album_ranks, beyond_cap, evidence_after_reentry, ledger_at_visit
from taiko_bot.makina import chapters, collection, goal_rewards, progress_index, wardrobe_catalog, weekly_budget
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.reward_policy import RewardPolicy
from taiko_bot.makina.reward_weeks import week_start


def goal_limits(observations):
    """Collapse same-target upgrades, then take the best single award per chart."""
    values = {'daily': (3, 5), 'growth': (6, 10), 'stretch': (12, 20)}
    ordinary = {fact['target'] for fact in observations if fact['kind'] == 'goal'}
    best = Counter()
    for fact in observations:
        passed, upgraded = values[fact['level']]
        value = upgraded if fact['gold'] else passed
        if fact['kind'] == 'gold' and fact['target'] not in ordinary:
            value -= passed
        best[fact['chart']] = max(value, best[fact['chart']])
    return best


def extras(played, prior, observations):
    earned = {}
    if played:
        earned['first_play'] = 5
        if prior:
            earned['two_weeks'] = 5
    if {fact['level'] for fact in observations} == {'daily', 'growth', 'stretch'}:
        earned['three_levels'] = 10
    if len({fact['chart'] for fact in observations if fact['gold']}) >= 3:
        earned['three_golds'] = 15
    return earned


def bond_value(db, player, stamp, rules, plays, observations, opportunities):
    # Use raw dated evidence for long challenges. An auto-issued replay alias and
    # a later gold on an existing pass do not open the 30-day route.
    reached = {item['event'] for item in observations if item['kind'] == 'goal'}
    credited = {kind for row in opportunities.values() if row['slot'] for kind in json.loads(row['behaviors'])}
    originals = set(map(tuple, db.execute("""SELECT e.chart,e.publication FROM practice_event e
        JOIN weekly_reward_opportunity o ON o.player=e.player AND o.event_id=e.id
        WHERE e.player=? AND e.reward_week=? AND e.kind='play' AND o.slot IS NOT NULL""", (player, stamp))))
    directions, long = set(), False
    rows = db.execute("""SELECT e.id,e.chart,e.spec,e.occurred_at,e.interval_start,e.interval_end,t.started_at,
        CASE WHEN e.kind='goal' THEN json_extract(e.detail,'$.delta') END AS delta,e.publication,e.kind,
        CASE WHEN e.kind='goal' THEN json_extract(e.detail,'$.previous_observation.record.stage_cnt') END AS prior
        FROM practice_event e LEFT JOIN practice_target t ON e.player=t.player AND e.target_id=t.id
        WHERE e.player=? AND e.reward_week=? AND e.kind<>'gold'""", (player, stamp))
    for event, chart, raw, when, start, end, offered, delta, pub, kind, prior in rows:
        if chart not in plays:
            continue
        spec = json.loads(raw)
        behavior = spec.get('behavior_category', spec['category'])
        # An exploration request is fulfilled by the actual play. A
        # signed replay on a known chart can coexist with a specialist
        # direction, even when its ACK arrives after the slot was filled.
        if kind == 'goal' and spec['action']['kind'] == 'explore_chart':
            continue
        if kind == 'goal' and behavior == 'replay':
            assert prior and prior > 0 and spec['kind'] == 'play'
            if (chart, pub) in originals:
                credited.add('replay')
        if behavior in ('discovery', 'replay', 'score_growth', 'specialist', 'crown'):
            directions.add(behavior)
        if event in reached:
            if (chart, pub) in originals:
                credited.add(behavior)
            # The last play can be dated even when the *first* success
            # cannot. The entire multi-play interval must fit in this week.
            lower, upper = (start, end) if delta > 1 or when is None else (when, when)
            if lower is not None and upper is not None and stamp <= lower <= upper < stamp + WEEK:
                long |= lower - offered >= 30 * 86400
    facts = weekly_budget.bond_week(db, player, stamp, rules)
    expected = len(plays), credited, directions, long
    assert (facts.charts, facts.credited, facts.directions, facts.long) == expected, (facts, expected)
    points = sum(len(plays) >= n for n in (1, 3, 6))
    diverse = len(directions) >= 3
    categories = max(0, len(credited) - 1)
    ordinary = min(4, max(points, categories))
    awarded = min(4, max(points + int(diverse or long), categories))
    return dict(bond=awarded, directions=len(directions), long=int(long),
                varied_bonus=int(diverse and awarded > ordinary),
                challenge_bonus=int(not diverse and long and awarded > ordinary))


def pay(db, player, stamp, rules, plays, observations, prior):
    policy, used, growth = weekly_budget.week_value(db, player, stamp)
    assert policy == RewardPolicy() and used == min(12, len(plays)) and growth == used * 100 // 12
    assert [(tier['growth'], tier['exp'], tier['sand']) for tier in rules['tiers']] == [
        (20, 10, 10), (40, 15, 10), (60, 20, 15), (80, 25, 20), (100, 30, 25)]
    opportunities = {row['chart']: row for row in db.execute(
        'SELECT * FROM weekly_reward_opportunity WHERE player=? AND week=?', (player, stamp))}
    assert set(opportunities) == set(plays)
    assert sorted(row['slot'] for row in opportunities.values() if row['slot']) == list(range(1, used + 1))
    assert sum(row['growth'] for row in opportunities.values()) == growth
    expected_slots = {}
    for chart, row in opportunities.items():
        assert row['event_id'] in plays[chart]
        if row['slot']:
            n = row['slot']
            assert row['growth'] == n * 100 // 12 - (n - 1) * 100 // 12
            expected_slots[row['reward_id']] = (row['event_id'], row['growth'])
        else:
            assert row['reward_id'] is None and row['growth'] == 0
    tiers, practices, credited, bonuses, bond = {}, {}, Counter(), {}, 0
    for row in db.execute('SELECT * FROM reward WHERE player=? AND week=?', (player, stamp)):
        kind = row['kind']
        exp, sand = row['exp'], row['sand']
        if kind in ('WeeklyTier', 'CompensationTier'):
            assert row['tier'] not in tiers
            tiers[row['tier']] = (exp, sand)
        elif kind == 'PracticeReward':
            practices[row['id']] = (json.loads(row['reference'])['event'], row['raw'])
            assert exp == sand == 0
        elif kind == 'GoalReward':
            data = json.loads(row['reference'])
            assert exp == sand and exp > 0
            assert any(f['event'] == data['event'] and f['chart'] == data['chart'] and f['level'] == data['level']
                       for f in observations)
            credited[data['chart']] += exp
        elif kind == 'WeeklyExtra':
            extra = json.loads(row['reference'])['extra']
            assert extra not in bonuses and exp == sand
            bonuses[extra] = exp
        else:
            assert kind == 'CompensationBond' and exp == sand == 0
        assert kind == 'CompensationBond' or not row['bond']
        assert kind == 'PracticeReward' or not row['raw']
        bond += row['bond']
    assert practices == expected_slots
    assert tiers == {i: (t['exp'], t['sand']) for i, t in enumerate(rules['tiers'], 1) if t['growth'] <= growth}
    base_exp, base_sand = (sum(t[i] for t in tiers.values()) for i in (0, 1))
    assert base_exp <= 100 and base_sand <= 80 and growth <= 100
    eligible = goal_limits(observations)
    assert sum(credited.values()) == min(100, sum(eligible.values())) and credited <= eligible
    assert bonuses == extras(bool(plays), prior, observations)
    expected = bond_value(db, player, stamp, rules, plays, observations, opportunities)
    assert bond == expected['bond'], (bond, expected)
    return dict(slots=used, growth=growth, base_exp=base_exp, base_sand=base_sand, goals=sum(credited.values()),
                extras=sum(bonuses.values()), levels=int('three_levels' in bonuses),
                golds=int('three_golds' in bonuses),
                different=len(plays), beyond=len(plays) - used, multi=len(observations) - len(eligible), **expected)


def events(db, player, name):
    plays, own, readings = defaultdict(lambda: defaultdict(set)), defaultdict(set), defaultdict(Counter)
    unplaced = Counter()
    for row in db.execute('SELECT * FROM practice_event WHERE player=? ORDER BY id', (player,)):
        stamp, chart, kind = row['reward_week'], row['chart'], row['kind']
        spec = json.loads(row['spec'])
        if spec.get('origin') == 'self':
            assert row['target_id'] is None and spec.get('action') is None and kind not in ('goal', 'gold')
            if kind == 'play':
                own[stamp].add(chart)
        elif kind == 'play':
            assert name not in SELF_ONLY and spec.get('action')
        if kind in ('goal', 'gold'):
            assert row['target_id'] is not None and spec['action']
        if stamp is None:
            assert row['occurred_at'] is None
            unplaced[kind] += 1
            continue
        assert stamp >= ANCHOR and week_start(stamp) == stamp
        if row['occurred_at']:
            assert week_start(row['occurred_at']) == stamp
        if kind == 'play':
            plays[stamp][chart].add(row['id'])
        readings[stamp][kind] += 1
    assert not unplaced['play']
    return plays, own, readings, unplaced


def audit_weeks(db, player, data):
    name, timeline = data['name'], data['timeline']
    offset = data['offset']
    plays, own, readings, unplaced = events(db, player, name)
    observations = defaultdict(list)
    for goal in goal_rewards.facts(db, player, check_display=True):
        if goal['week'] is not None:
            # A specialist pass or FC can have a proven week while its score upgrade straddles Monday.
            clock = goal.get('gold_clock')
            if clock:
                lower = clock['occurred_at'] or clock['interval_start']
                upper = clock['occurred_at'] or clock['interval_end']
                assert lower is not None and upper is not None and lower <= upper
                period = week_start(lower) if week_start(lower) == week_start(upper) else None
                assert clock['reward_week'] == period
                goal = dict(goal, gold=period == goal['week'])
            observations[goal['week']].append(goal)
    rules = {row[0]: json.loads(row[1]) for row in db.execute('SELECT week,rules FROM cycle WHERE player=?', (player,))}
    expected = {ANCHOR + i * WEEK for i, row in enumerate(timeline) if row['distinct']}
    assert set(plays) == expected, (name, sorted(set(plays) ^ expected))
    assert set(stamp for stamp, in db.execute('SELECT DISTINCT week FROM reward')) == expected
    assert not set(observations) - expected
    if name in SELF_ONLY:
        assert not data['final']['tables']['practice_target'] and not data['final']['sheets']
    result = []
    for index, record in enumerate(timeline):
        stamp = ANCHOR + index * WEEK
        if stamp not in expected:
            result.append({})
            continue
        assert len(plays[stamp]) == record['distinct'], (name, index + 1, len(plays[stamp]), record['distinct'])
        try:
            row = pay(db, player, stamp, rules[stamp], plays[stamp], observations[stamp], stamp - WEEK in expected)
        except AssertionError as exc:
            raise AssertionError((name, index + 1, stamp, exc.args)) from exc
        row.update(own=len(own[stamp]), plays=readings[stamp]['play'], pb=readings[stamp]['growth-pb'],
                   ratings=readings[stamp]['growth-flag'], crowns=readings[stamp]['growth-crown'],
                   completed=len(observations[stamp]), golden=sum(item['gold'] for item in observations[stamp]))
        attempts = record['stages'] - (timeline[index - 1]['stages'] if index else 0)
        assert row['plays'] == (record['distinct'] if data['habit']['late'] else attempts)
        if name in SELF_ONLY:
            assert row['own'] == row['different'] and not row['goals'] and not row['levels'] and not row['golds']
        if name == '长期无PB':
            assert row['pb'] == row['ratings'] == row['crowns'] == 0
        if name == '同谱专练':
            assert row['slots'] == 1 and row['plays'] == 3 and row['growth'] == 8
        result.append(row)
    if name == '长期无PB':
        assert not unplaced
        assert not db.execute("SELECT 1 FROM personal_memory WHERE kind IN ('pb','combo','debut','gold')").fetchone()
    if name == '全连全良老玩家':
        assert data['original']['fc'] == 130 and data['original']['perfect'] == 50
        assert not db.execute("""SELECT 1 FROM practice_event WHERE kind='growth-crown'
            AND CAST(substr(chart,6) AS INTEGER)<=130""").fetchone()
    if name == '几十条成绩':
        assert data['original']['rows'] == 34 and data['original']['played'] == 28
    if name == '自主为主':
        assert sum(row['goals'] for row in result) and sum(row['own'] for row in result)
    if name == '满级藏家':
        assert data['checkpoints']['0']['bought'] >= len(GOODS) - 2
        assert timeline[offset - 1]['sheets'] == timeline[-1]['sheets']
    return result, unplaced


def audit_inventory(db, player, data, weeks):
    items, _ = collection.holdings(db, player)
    purchases, seasons = {}, set()
    for item, price, stamp in db.execute('SELECT item_id,price,purchased_at FROM purchase'):
        part = GOODS[item]
        assert item in items and items[item] == stamp and item not in purchases
        assert part.price == price and wardrobe_catalog.started(part, stamp)
        purchases[item] = price
        if season := getattr(part, 'theme', None):
            catalog = next(entry for entry in wardrobe_catalog.THEMES if entry.number == season)
            if stamp >= catalog.end:
                seasons.add(item)
    assert set(items).intersection(GOODS) == purchases.keys()
    total = Counter()
    for record in weeks:
        total.update(record)
    extra = total['goals'] + total['extras']
    profile = (total['base_exp'] + extra, total['base_sand'] + extra, total['bond'])
    assert tuple(db.execute('SELECT exp,sand,bond FROM profile').fetchone()) == profile
    assert tuple(db.execute('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward').fetchone()) == profile
    assert tuple(data['final'][k] for k in ('exp', 'sand', 'bond')) == profile
    assert collection.available_sand(db, player) == profile[1] - sum(purchases.values()) >= 0
    assert data['final']['bought'] == len(purchases) and data['final']['spent'] == sum(purchases.values())
    if data['final']['nickname']:
        assert data['final']['nickname'] == '小夏'
    return len(seasons)


def audit_reviews(db, player, data):
    """Check every rendered period against the underlying distinct timed plays."""
    times, charts, own = [], [], []
    for at, chart, spec in db.execute("SELECT occurred_at,chart,spec FROM practice_event WHERE player=? "
                                     "AND kind='play' ORDER BY occurred_at", (player,)):
        # This fixture has a verified last-play time even for a delayed multi-play interval.
        assert at is not None
        times.append(at)
        charts.append(chart)
        own.append(json.loads(spec).get('origin') == 'self')
    periods, words = set(), Counter()
    for kind, start, end, payload in db.execute('SELECT kind,start_at,end_at,payload FROM makina_review'):
        body = json.loads(payload)
        indexes = range(bisect_left(times, start), bisect_left(times, end))
        expected = len({charts[i] for i in indexes})
        if kind in ('season', 'year'):
            periods.add((kind, start, end))
            assert body['charts'] == expected, (data['name'], kind, start, body['charts'], expected)
            if data['name'] == '长期无PB':
                assert not body['bests'] and not body['breakthroughs']
        else:
            assert body['counts']['charts'] == expected, (data['name'], kind, start, body['counts'], expected)
            assert body['independent'] == len({charts[i] for i in indexes if own[i]})
            if kind == 'week':
                words[body['opening'], body['closing']] += 1
    latest = db.execute("SELECT MAX(delivered_at) FROM makina_visit").fetchone()[0]
    first = chapters.origin(db, player, latest)
    assert periods == {(kind, start, end) for kind, _, start, end in chapters._ended(first, latest)}
    revised, last = db.execute("SELECT SUM(revision>1),MAX(updated_at) FROM personal_memory").fetchone()
    return dict(letters=sum(words.values()), word_pairs=len(words), revised=revised or 0,
                last_card_week=(last - ANCHOR) // WEEK + 1 if last else None,
                gaps=db.execute('SELECT COUNT(*) FROM practice_evidence_gap').fetchone()[0])


def audit(directory, name):
    data = json.loads((directory / (name + '.json')).read_text(encoding='utf-8'))
    path = directory / (name + '.sqlite3')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchone()
        player, = db.execute('SELECT player FROM profile').fetchone()
        assert progress_index.audit(db, player, load_rules(), deep=True), (name, 'full vs incremental')
        weeks, unplaced = audit_weeks(db, player, data)
        after_season = audit_inventory(db, player, data, weeks)
        titles = dict(db.execute('SELECT kind,COUNT(*) FROM personal_memory GROUP BY kind'))
        coverage = audit_reviews(db, player, data)
        proofs = evidence_after_reentry(db, player)
        assert sum(proofs.values()) == data['final']['tables']['practice_event']
        audit = dict(name=name, weeks=weeks, unplaced=unplaced, after_season=after_season, memories=titles,
                     proofs=proofs,
                     ranks=album_ranks(db, player, load_rules()),
                     coverage=coverage, assets=ledger_at_visit(db, player, data), beyond=beyond_cap(db, player))
        (directory / (name + '.audit.json')).write_text(json.dumps(audit, ensure_ascii=False), encoding='utf-8')
        print(name, 'OK', len(weeks), data['final']['tables']['practice_event'],
              after_season, dict(unplaced), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--players', default=','.join(PLAYERS))
    args = parser.parse_args()
    _, root = isolated()
    for player_name in args.players.split(','):
        audit(root, player_name)
