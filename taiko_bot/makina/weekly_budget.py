"""Immutable per-chart/week opportunities; reward tiers have a fixed denominator."""
import json

from .reward_policy import RewardPolicy
from .ledger import credit, encode, publication
from .reward_weeks import WEEK


def ensure_week(conn, grant, week, now, rules, policy):
    player = grant.player_id
    row = conn.execute('SELECT * FROM weekly_reward_budget WHERE player=? AND week=?', (player, week)).fetchone()
    if row:
        return row
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    legacy_growth = 0
    if cycle:
        paid_tier = conn.execute('SELECT COALESCE(MAX(tier),0) FROM reward WHERE player=? AND week=?',
                                 (player, week)).fetchone()[0]
        legacy_growth = json.loads(cycle['rules'])['tiers'][paid_tier-1]['growth'] if paid_tier else 0
    else:
        conn.execute('INSERT INTO cycle(player,week,end_at,grace_end,frozen_publication,rules,starting_crowns,original_cap) '
                     'VALUES(?,?,?,?,?,?,?,?)', (player, week, week+WEEK, week+WEEK+rules['cycle']['grace_hours']*3600,
                     encode(publication(grant)), encode(rules), '{}', 100))
    prior = {}
    for spec, reward_id in conn.execute('SELECT m.spec,r.id FROM reward r JOIN mission m ON '
            '(m.player,m.week,m.id)=(r.player,r.week,r.mission_id) WHERE r.player=? AND r.week=? ORDER BY r.id',
            (player, week)):
        prior.setdefault(json.loads(spec)['chart'], reward_id)
    conn.execute('INSERT INTO weekly_reward_budget VALUES(?,?,?,?,?,?)',
                 (player, week, encode(policy.snapshot()), min(100, legacy_growth),
                  min(len(prior), policy.opportunities), now))
    for position, (chart, reward_id) in enumerate(prior.items(), 1):
        conn.execute('INSERT INTO weekly_reward_opportunity(player,week,chart,legacy_reward,slot,growth,reason,recorded_at) '
                     'VALUES(?,?,?,?,?,0,?,?)', (player, week, chart, reward_id,
                     position if position <= policy.opportunities else None, 'legacy_paid_week_preserved', now))
    return conn.execute('SELECT * FROM weekly_reward_budget WHERE player=? AND week=?', (player, week)).fetchone()


def week_value(conn, player, week):
    row = conn.execute('SELECT * FROM weekly_reward_budget WHERE player=? AND week=?', (player, week)).fetchone()
    policy = RewardPolicy.from_snapshot(json.loads(row['policy']))
    used = conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity WHERE player=? AND week=?',
                        (player, week)).fetchone()[0]
    return policy, used, max(row['legacy_growth'], policy.growth(used))


def spend(conn, grant, event, now, rules, policy, behaviors):
    """A claim/verification timestamp can never choose the reward week."""
    week = event['reward_week']
    if week is None:
        return None
    player, chart = grant.player_id, event['chart']
    ensure_week(conn, grant, week, now, rules, policy)
    if conn.execute('SELECT 1 FROM weekly_reward_opportunity WHERE player=? AND week=? AND chart=?',
                    (player, week, chart)).fetchone():
        return None
    policy, used, before = week_value(conn, player, week)
    cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
    reward_id = None
    slot = used + 1 if used < policy.opportunities else None
    growth = max(0, policy.growth(used+1)-before) if slot else 0
    if slot:
        credited = dict(json.loads(cycle['rules']), version=policy.version, normalization_version=policy.growth_version)
        credit(conn, player, cycle, credited, 'PracticeReward', 'continuous/play/'+chart, now,
               '按实际游玩所属自然周记入谱面奖励机会', encode(dict(event=event['id'], week=week)), raw=growth)
        reward_id = conn.execute('SELECT id FROM reward WHERE player=? AND week=? AND entitlement=?',
                                 (player, week, 'continuous/play/'+chart)).fetchone()[0]
    conn.execute('INSERT INTO weekly_reward_opportunity(player,week,chart,event_id,slot,growth,reward_id,'
                 'behaviors,settled_publication,reason,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                 (player, week, chart, event['id'], slot, growth, reward_id, encode(sorted(set(behaviors))), grant.publication_id,
                  'credited' if slot else 'weekly_opportunity_limit', now))
    return dict(week=week, chart=chart, credited=slot is not None, growth=growth)


def award_weeks(conn, grant, now, rules, *, changed=(), since=None):
    player = grant.player_id
    due = conn.execute("SELECT b.* FROM weekly_reward_budget b JOIN cycle c USING(player,week) WHERE b.player=? "
                       "AND (? IS NULL OR b.week IN (SELECT value FROM json_each(?)) OR c.grace_end>? AND c.grace_end<=?) "
                       "ORDER BY b.week", (player, since, encode(sorted(changed)), since, now))
    for budget in due.fetchall():
        week = budget['week']
        # Adoption and a profile query cannot revalue old payouts. A newly verified
        # opportunity is required before the candidate can award this week's tiers.
        if not conn.execute('SELECT 1 FROM weekly_reward_opportunity WHERE player=? AND week=? '
                            'AND event_id IS NOT NULL AND slot IS NOT NULL', (player, week)).fetchone():
            continue
        policy, used, growth = week_value(conn, player, week)
        cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
        frozen_rules = json.loads(cycle['rules'])
        credited = dict(frozen_rules, version=policy.version, normalization_version='fixed-weekly-opportunities/1')
        paid_tiers = {r[0] for r in conn.execute('SELECT tier FROM reward WHERE player=? AND week=? AND tier IS NOT NULL',
                                                 (player, week))}
        for tier, award in enumerate(frozen_rules['tiers'], 1):
            if tier in paid_tiers or growth < award['growth']:
                continue
            # Goal rewards have their own weekly cap and never displace a play tier.
            amounts = conn.execute('SELECT COALESCE(SUM(exp),0),COALESCE(SUM(sand),0) FROM reward '
                                   "WHERE player=? AND week=? AND kind NOT IN ('GoalReward','WeeklyExtra')",
                                   (player, week)).fetchone()
            credit(conn, player, cycle, credited, 'WeeklyTier' if now < week+WEEK else 'CompensationTier',
                   f'tier/{tier}', now, '固定周奖励次数预算达到成长档位',
                   encode(dict(week=week, used=used, opportunities=policy.opportunities)), tier=tier,
                   exp=min(award['exp'], max(0, policy.exp_cap-amounts[0])),
                   sand=min(award['sand'], max(0, policy.sand_cap-amounts[1])))
        if now < cycle['grace_end']:
            continue
        kinds = set()
        for row in conn.execute('SELECT behaviors FROM weekly_reward_opportunity WHERE player=? AND week=? AND slot IS NOT NULL',
                                (player, week)):
            kinds.update(json.loads(row[0]))
        bond = frozen_rules['bond_by_behavior_count'][min(len(kinds), len(frozen_rules['bond_by_behavior_count'])-1)]
        paid = conn.execute('SELECT COALESCE(SUM(bond),0) FROM reward WHERE player=? AND week=?', (player, week)).fetchone()[0]
        if bond > paid:
            credit(conn, player, cycle, credited, 'CompensationBond', f'continuous/bond/{bond}', now,
                   '按已获名额的可信行为类别补记羁绊', encode(dict(week=week)), bond=bond-paid)
