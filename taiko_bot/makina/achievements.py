"""Derive permanent stages exclusively from the player's verified growth ledger."""
from collections import Counter, defaultdict
import json

from . import bond_catalog, goal_rewards
from .collection_catalog import ACHIEVEMENTS, ACHIEVEMENT_VERSION
from .ledger import activity, balances, encode
from .views import level_progress


def legacy_events(conn, player):
    return conn.execute("""
        SELECT id,week,spec,reference,event_id FROM (
          SELECT m.id,m.week,m.spec,e.reference,e.id AS event_id,
                 ROW_NUMBER() OVER (PARTITION BY m.id ORDER BY e.id) AS position
          FROM evidence_event e JOIN mission m
          ON (m.player,m.week,m.id)=(e.player,e.week,e.mission_id)
        WHERE e.player=? AND e.achieved=1 AND e.grade IN ('A','B') ) AS ranked WHERE position=1""", (player,))


def progress(conn, player, rules):
    """Full replay for audits and pre-continuous ledgers."""
    counts = Counter()
    charts = defaultdict(set)
    weeks = defaultdict(set)
    specialist_proofs = set()
    last_event = 0
    for _, week, raw, proof, event in legacy_events(conn, player):
        spec = json.loads(raw)
        category = spec.get('category')
        behavior = spec.get('behavior_category', category)
        chart = spec.get('chart')
        if not chart or behavior == 'commission' or behavior not in rules['categories']:
            continue
        if category not in (behavior, 'commission'):
            continue
        last_event = max(last_event, event)
        counts['practice'] += 1
        counts['commission'] += category == 'commission'
        if behavior == 'specialist':
            specialist_proofs.add(proof)
        weeks[week].add(behavior)
        charts[behavior].add(chart)
    from .continuous_history import records
    continuous_refs, continuous_crowns, commissions = set(), set(), set()
    practice_through = 0
    for row in records(conn, player):
        behavior, chart = row['behavior'], row['chart']
        # A standing can certify a signed goal without proving a new
        # practice. Only attendance receipts contribute to this count.
        if row['kind'] == 'play':
            continuous_refs.add(row['reference'])
        if row['commission_key'] is not None:
            commissions.add(row['commission_key'])
        practice_through = max(practice_through, row['event_id'])
        if row['week'] is not None:
            weeks[row['week']].add(behavior)
        charts[behavior].add(chart)
        if behavior == 'specialist':
            specialist_proofs.add(row['reference'])
        if behavior == 'crown':
            for stage in row['crown_stages']:
                continuous_crowns.add((chart, stage))
    golds, stretches, levels_by_week = set(), set(), defaultdict(set)
    for fact in goal_rewards.facts(conn, player):
        if fact['gold']:
            golds.add(fact['target'])
        if fact['level'] == 'stretch':
            stretches.add(fact['target'])
        if fact['week'] is not None:
            levels_by_week[fact['week']].add(fact['level'])
    counts.update(gold_pass=len(golds), stretch_pass=len(stretches),
                  three_level_week=sum(len(levels) == 3 for levels in levels_by_week.values()))
    counts['practice'] += len(continuous_refs)
    counts['commission'] += len(commissions)
    for family, behavior in [('exploration', 'discovery'), ('score', 'score_growth'), ('replay', 'replay')]:
        counts[family] = len(charts[behavior])
    counts['specialist'] = len(specialist_proofs)
    counts['variety_week'] = sum(len(kinds) >= 4 for kinds in weeks.values())
    known_crowns = {(row[0], row[1]) for row in conn.execute("""
        SELECT c.chart,c.stage FROM crown_milestone c JOIN evidence_event e ON e.id=c.evidence_id
        WHERE c.player=? AND e.player=c.player AND e.achieved=1 AND e.grade IN ('A','B')
        """, (player,))}
    for stage in (1, 2, 3):
        counts[('clear', 'fc', 'df')[stage - 1]] = sum(s == stage for _, s in known_crowns | continuous_crowns)
    high_weeks, last_reward = conn.execute("""
        SELECT COUNT(DISTINCT CASE WHEN tier IN (4,5) THEN week END),COALESCE(MAX(id),0)
        FROM reward WHERE player=?""", (player,)).fetchone()
    totals = balances(conn, player)
    levels = level_progress(totals, bond_catalog.effective(conn, player, rules))
    counts.update(high_growth_week=high_weeks, makina_level=levels['level'], bond_level=levels['bond_level'])
    counts['companion'] = int(levels['level'] >= 10) + int(levels['bond_level'] >= 5)
    reference = encode(dict(evidence_through=last_event, reward_through=last_reward,
                            **(dict(practice_through=practice_through) if practice_through else {})))
    return counts, reference


def reconcile(conn, player, week, now, rules, *, legacy, incremental=False):
    if incremental:
        from .progress_index import update
        counts, reference = update(conn, player, rules)
    else:
        counts, reference = progress(conn, player, rules)
    unlocked = dict(conn.execute('SELECT achievement_id,legacy_verified FROM achievement_unlock WHERE player=?',
                                 (player,)))
    added = []
    for stage in ACHIEVEMENTS:
        if stage.id in unlocked or counts[stage.family] < stage.threshold:
            continue
        conn.execute('INSERT INTO achievement_unlock VALUES(?,?,?,?,?,?)',
                     (player, stage.id, now, ACHIEVEMENT_VERSION, reference, int(legacy)))
        if stage.item_id:
            conn.execute('INSERT INTO inventory_entitlement VALUES(?,?,?,?) ON CONFLICT(player,item_id) DO NOTHING',
                         (player, stage.item_id, now, 'achievement/' + stage.id))
        activity(conn, player, week, 'LegacyAchievement' if legacy else 'AchievementUnlocked',
                 now, stage.name, 'achievement/' + stage.id)
        unlocked[stage.id] = legacy
        added.append(stage.id)
    return counts, unlocked, added
