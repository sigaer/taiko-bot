"""Immutable per-chart/week opportunities; reward tiers have a fixed denominator."""
from dataclasses import dataclass
import json

from . import bond_catalog, goal_rewards, weekly_tiers
from .reward_policy import RewardPolicy
from .ledger import credit, encode, publication
from .release_calendar import ANCHOR
from .reward_weeks import WEEK

BOND_ENTRY, REPAIR_WEEKS = 'weekly-bond/1', 12


def resume_after_rollback(conn, player, through):
    """Restore only the piece of a Monday's contract an older binary could not write.

    A pre-release account, a budget predating enrolment and an existing
    weekly rule are all left alone. Never alter the original tier/slot
    policy or rate an old reward a second time.
    """
    if through < ANCHOR:
        return set()
    anchors = [json.loads(row[0]) for row in conn.execute(
        "SELECT value FROM makina_setting WHERE player=? AND name LIKE ?", (player, 'practice.anchor.%'))]
    if not anchors:
        return set()
    enrolled = min(a.get('enrolled', a['start']) for a in anchors)
    rows = conn.execute("""SELECT c.week,c.rules FROM cycle c JOIN weekly_reward_budget b USING(player,week)
        WHERE c.player=? AND c.week BETWEEN ? AND ? AND b.created_at>=?""",
                        (player, max(ANCHOR, enrolled + 1), through, enrolled)).fetchall()
    restored = set()
    for week, raw in rows:
        rules = json.loads(raw)
        if 'weekly_bond' not in rules and bond_catalog.table(week):
            conn.execute("UPDATE cycle SET rules=? WHERE player=? AND week=? AND rules=?",
                         (encode(bond_catalog.frozen(rules, week)), player, week, raw))
            restored.add(week)
    return restored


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
                     encode(publication(grant)), encode(bond_catalog.frozen(rules, week)), '{}', 100))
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
    value = weekly_tiers.read(conn, player, week)
    return value.policy, value.used, value.growth


@dataclass(slots=True)
class _Slots:
    policy: RewardPolicy
    rules: dict
    legacy_growth: int
    taken: set
    revised: bool


class Opportunities:
    """One writer, one frozen policy and at most 12 paid chart keys per touched week.

    The database keeps the original attempted order and all over-limit
    facts. No in-process state survives the current ledger transaction.
    """
    def __init__(self, conn, grant, now, rules, policy, restored):
        self.conn, self.grant, self.now = conn, grant, now
        self.rules, self.policy = rules, policy
        self.weeks, self.credited, self.changed = {}, set(), set(restored)

    def _slots(self, week):
        if week not in self.weeks:
            row = ensure_week(self.conn, self.grant, week, self.now, self.rules, self.policy)
            policy = RewardPolicy.from_snapshot(json.loads(row['policy']))
            args = (self.grant.player_id, week)
            raw = self.conn.execute('SELECT rules FROM cycle WHERE player=? AND week=?', args).fetchone()[0]
            rules = dict(json.loads(raw), version=policy.version, normalization_version=policy.growth_version)
            paid, revised = weekly_tiers.slots(self.conn, *args)
            self.weeks[week] = _Slots(policy, rules, row['legacy_growth'], {r[0] for r in paid}, revised)
        return self.weeks[week]

    def spend(self, event, behaviors):
        week = event['reward_week']
        if week is None:
            return
        player, chart = self.grant.player_id, event['chart']
        slots = self._slots(week)
        if slots.revised:
            self.changed.add(week)
        if chart in slots.taken:
            return
        used = len(slots.taken)
        slot = used + 1 if used < slots.policy.opportunities else None
        growth, reward = 0, None
        if slot:
            before = max(slots.legacy_growth, slots.policy.growth(used))
            growth = max(0, slots.policy.growth(slot) - before)
            key = 'continuous/play/'+chart
            reward = credit(self.conn, player, dict(week=week), slots.rules, 'PracticeReward', key, self.now,
                            '按实际游玩所属自然周记入谱面奖励机会', encode(dict(event=event['id'], week=week)), raw=growth)
            if reward is None:
                reward = self.conn.execute('SELECT id FROM reward WHERE player=? AND week=? AND entitlement=?',
                                           (player, week, key)).fetchone()[0]
        cursor = self.conn.execute('INSERT INTO weekly_reward_opportunity(player,week,chart,event_id,slot,growth,reward_id,'
                 'behaviors,settled_publication,reason,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) '
                 'ON CONFLICT(player,week,chart) DO NOTHING',
                 (player, week, chart, event['id'], slot, growth, reward, encode(sorted(set(behaviors))),
                  self.grant.publication_id, 'credited' if slot else 'weekly_opportunity_limit', self.now))
        if slot:
            if not cursor.rowcount:
                raise ValueError('原有周名额和已发放记录不一致')
            slots.taken.add(chart)
            self.credited.add(chart)
            self.changed.add(week)


@dataclass(frozen=True, slots=True)
class BondWeek:
    """Verified facts of one week. credited describes the first verified plays on charts with a slot."""
    charts: int
    credited: frozenset
    directions: frozenset = frozenset()
    long: bool = False

    def by_kinds(self, rules):
        values = rules['bond_by_behavior_count']
        return values[min(len(self.credited), len(values)-1)]

    def by_charts(self, rule):
        varied = len(self.directions) >= rule['directions'] or self.long
        return sum(self.charts >= n for n in rule['charts']) + int(varied) if self.charts else 0

    def value(self, rules):
        """The week's bond under its own frozen rules. The newer rule can add to the older one, never take away."""
        old, rule = self.by_kinds(rules), rules.get('weekly_bond')
        return min(rule['cap'], max(old, self.by_charts(rule))) if rule else old


def _slot_directions(conn, player, first, milestones, allowed):
    """Only the first verified play on each chart with a slot gets the earlier guarantee."""
    result = {behavior for _, _, _, behavior in first.values() if behavior in allowed}
    revisions = []
    for chart, pub, behavior, revised in milestones:
        if chart not in first:
            continue
        _, event, issued, _ = first[chart]
        if pub == issued:
            result.add(behavior)
        elif revised:
            revisions.append((event, behavior, revised))
    if not revisions:
        return result
    # A correction can locate a real PB at a different publication of
    # this same play. Never count a later attempt towards the first one.
    from .practice_repair import same_gap_play
    # At most twelve bound IDs. A JSON set can cause PostgreSQL under
    # RLS to scan the entire player history instead of just these rows.
    ids = sorted({event for event, _, _ in revisions})
    originals = dict(conn.execute('SELECT id,detail FROM practice_event WHERE player=? AND id IN ('
                                  + ','.join('?' for _ in ids) + ')', (player, *ids)))
    result.update(behavior for event, behavior, raw in revisions
                  if same_gap_play(originals[event], json.loads(raw)['current_observation']))
    return result


def bond_week(conn, player, week, rules, *, settle=False):
    from .practice_revision import current
    args = (player, week)
    credited, paid = set(), set()
    for raw, chart, event in conn.execute(
            'SELECT behaviors,chart,event_id FROM weekly_reward_opportunity WHERE player=? AND week=? AND slot>0', args):
        if event is not None and week >= ANCHOR and rules.get('weekly_bond'):
            paid.add(chart)
        else:
            credited.update(json.loads(raw))
    if settle and not rules.get('weekly_bond'):
        return BondWeek(0, frozenset(credited))
    # A later PB or crown on a chart that already used its slot is still a practice direction.
    allowed = rules['categories'].keys() - {'commission'}
    charts, directions, goals = set(), set(), set()
    first, milestones = {}, []
    for chart, kind, raw, target, pub, revised, end, event in conn.execute(
            'SELECT chart,kind,spec,target_id,publication,CASE WHEN event_key LIKE ? THEN detail END,'
            'COALESCE(occurred_at,interval_end),id '
            'FROM practice_event e WHERE player=? AND reward_week=? '
            "AND kind IN ('play','goal','growth-pb','growth-flag','growth-crown') AND " + current(),
            ('revision/%', *args)):
        spec = json.loads(raw)
        if kind == 'goal' and goal_rewards.basic_exploration(spec):
            continue
        behavior = spec.get('behavior_category', spec['category'])
        directions.add((chart, behavior))
        if kind == 'play':
            charts.add(chart)
            if chart in paid and end is not None:
                # A gap can hide an earlier play in the very same week or
                # disprove the original one. Order by the proven time (or
                # interval upper bound), never by when a sync arrived.
                play = (end, event, pub, behavior)
                first[chart] = min(first.get(chart, play), play)
        else:
            if kind == 'goal':
                goals.add((chart, target))
            if chart in paid and behavior in allowed:
                milestones.append((chart, pub, behavior, revised))
    credited.update(_slot_directions(conn, player, first, milestones, allowed))
    directions = frozenset(kind for chart, kind in directions if chart in charts and kind in allowed)
    facts = BondWeek(len(charts), frozenset(credited), directions)
    # Rechecking 30 days of evidence is only worth it while it can still add the point.
    goals = {target for chart, target in goals if chart in charts}
    if goals and not (settle and facts.value(rules) == _best(facts, rules)):
        from .shared_experience import long_challenges
        facts = BondWeek(len(charts), facts.credited, directions,
                         not goals.isdisjoint(long_challenges(conn, player, week)))
    return facts


def ways(facts, rules, slots_left):
    """The shortest routes to one more point: (more charts, more directions, more directions on new charts)."""
    rule, want = rules.get('weekly_bond'), facts.value(rules) + 1
    kinds = next((n for n, value in enumerate(rules['bond_by_behavior_count']) if value >= want), None)
    fresh = kinds - len(facts.credited) if kinds is not None and slots_left else None
    if not rule:
        return None, None, fresh
    if want > rule['cap']:
        return None, None, None
    reached = sum(facts.charts >= n for n in rule['charts'])
    varied = len(facts.directions) >= rule['directions'] or facts.long
    step = want - int(varied)
    charts = rule['charts'][step-1] - facts.charts if 1 <= step <= len(rule['charts']) else None
    directions = rule['directions'] - len(facts.directions) if facts.charts and not varied and reached + 1 >= want else None
    return charts, directions, fresh if charts is None and directions is None else None


def _best(facts, rules):
    return BondWeek(facts.charts, facts.credited, facts.directions, True).value(rules)


def _award_bond(conn, player, cycle, rules, credited, now):
    week, rule = cycle['week'], rules.get('weekly_bond')
    facts = bond_week(conn, player, week, rules, settle=True)
    bond = facts.value(rules)
    paid = conn.execute('SELECT COALESCE(SUM(bond),0) FROM reward WHERE player=? AND week=?', (player, week)).fetchone()[0]
    if bond <= paid:
        return
    reason, reference = '按已获名额的可信行为类别补记羁绊', dict(week=week)
    if rule:
        credited = dict(version=rule['version'], normalization_version=BOND_ENTRY)
        reason = '按本周的不同谱面和练习方向记入羁绊'
        reference.update(charts=facts.charts, credited=len(facts.credited), directions=len(facts.directions),
                         long=facts.long)
    credit(conn, player, cycle, credited, 'CompensationBond', f'continuous/bond/{bond}', now, reason,
           encode(reference), bond=bond-paid)


def award_weeks(conn, grant, now, rules, *, changed=(), since=None, touched=None):
    player = grant.player_id
    due = conn.execute("SELECT b.* FROM weekly_reward_budget b JOIN cycle c USING(player,week) WHERE b.player=? "
                       "AND (? IS NULL OR b.week IN (SELECT value FROM json_each(?)) OR c.grace_end>? AND c.grace_end<=?) "
                       "ORDER BY b.week", (player, since, encode(sorted(changed)), since, now))
    settled = set()
    for budget in due.fetchall():
        week = budget['week']
        # Adoption and a profile query cannot revalue old payouts. A newly verified
        # opportunity is required before the candidate can award this week's tiers.
        if not conn.execute('SELECT 1 FROM weekly_reward_opportunity WHERE player=? AND week=? '
                            'AND event_id IS NOT NULL AND slot>0', (player, week)).fetchone():
            continue
        value = weekly_tiers.read(conn, player, week, budget)
        policy, used, growth = value.policy, value.verified, value.growth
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
        if now >= cycle['grace_end']:
            _award_bond(conn, player, cycle, frozen_rules, credited, now)
            settled.add(week)
    # A late PB, crown or thirteenth chart adds no slot, but it can complete a closed week's bond.
    if touched is None:
        from .continuous_history import touched_weeks
        touched = touched_weeks(conn, player, now)
    # An earlier release running for a while closes weeks by the older rule only. Those weeks have plays
    # but no entry of the newer rule, which pays at least one point for any play.
    # Seek the at-most-12 closed weeks and their paid opportunities. A
    # reward-first scan would visit every historic payout on each update.
    missed = conn.execute(
        'SELECT c.week FROM cycle c WHERE c.player=? AND c.week>=? AND c.grace_end<=? AND EXISTS('
        'SELECT 1 FROM weekly_reward_opportunity o WHERE o.player=c.player AND o.week=c.week '
        'AND o.slot>0 AND o.event_id IS NOT NULL AND o.reward_id IS NOT NULL) AND NOT EXISTS('
        'SELECT 1 FROM reward b WHERE b.player=c.player AND b.week=c.week AND b.normalization_version=? '
        "AND b.entitlement IN ('continuous/bond/1','continuous/bond/2','continuous/bond/3','continuous/bond/4'))",
        (player, now - REPAIR_WEEKS * WEEK, now, BOND_ENTRY)).fetchall()
    for week in sorted((touched | {row[0] for row in missed}) - settled):
        cycle = conn.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
        rules_then = json.loads(cycle['rules']) if cycle and now >= cycle['grace_end'] else {}
        if rules_then.get('weekly_bond'):
            _award_bond(conn, player, cycle, rules_then, None, now)
