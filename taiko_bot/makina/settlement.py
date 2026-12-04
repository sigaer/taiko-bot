"""One cycle's evidence and incremental entitlements, inside the caller's transaction."""
import json

from . import candidates, evidence
from .reconciliation import histories, record_evidence
from .ledger import activity, credit, crown_state, encode
from .planning import available, missions, value_cycle
from .replacements import alternate, issue


def adjust(conn, player, cycle, rows, lost, grant, now, pool, reason):
    week, mid = cycle['week'], lost['id']
    candidate = alternate(cycle, rows, lost, pool, crown_state(conn, player))
    if candidate:
        rows.append(issue(conn, player, week, lost, candidate, reason))
        activity(conn, player, week, 'MissionReplaced', now, reason, grant.publication_id, mid)
    else:
        conn.execute("UPDATE mission SET status='invalid',reason=? WHERE id=?", (reason, mid))
        lost['status'] = 'invalid'
        activity(conn, player, week, 'CycleBudgetAdjusted', now, reason, grant.publication_id, mid)


def complete(conn, player, cycle, rows, row, rules, now, proof):
    eid, reference, outcome = proof
    week, mid = cycle['week'], row['id']
    spec = row['spec']
    stages = set(outcome.get('observed_crowns', ()))
    stages.add(outcome.get('observed_crown'))
    for stage in stages:
        if type(stage) is int and 1 <= stage <= 3:
            # Record actual counter transitions and the confirmed high water.
            # Unobserved lower counters are never filled in.
            conn.execute('INSERT INTO crown_milestone VALUES(?,?,?,?,?,?) '
                         'ON CONFLICT(player,chart,stage) DO NOTHING',
                         (player, spec['chart'], stage, week, mid, eid))
    before = value_cycle(cycle, rows)
    row['status'] = 'completed'
    after = value_cycle(cycle, rows)
    late = now >= cycle['grace_end']
    kind = 'CompensationMission' if late else 'MissionCompleted'
    conn.execute("UPDATE mission SET status='completed',completed_at=? WHERE id=?", (now, mid))
    activity(conn, player, week, kind, now, outcome['reason'], reference, mid)
    credit(conn, player, cycle, rules, kind, f'mission/{mid}', now, outcome['reason'], reference,
           raw=after['raw_earned'] - before['raw_earned'], mission=mid, evidence=eid)


def award_cycle(conn, player, cycle, rows, rules, now, publication_id, references):
    value = value_cycle(cycle, rows)
    week = cycle['week']
    closed = now >= cycle['grace_end']
    prior_proofs = [row[0] for row in conn.execute(
        'SELECT evidence_id FROM reward WHERE player=? AND week=? AND evidence_id IS NOT NULL ORDER BY id',
        (player, week))]
    ref = encode({'publication': publication_id, 'evidence': prior_proofs, 'new': references, 'week': week})
    for tier in range(1, value['paid_tiers'] + 1):
        award = rules['tiers'][tier - 1]
        kind = 'CompensationTier' if closed else 'WeeklyTier'
        credit(conn, player, cycle, rules, kind, f'tier/{tier}', now,
               '宽限期后凭新增证据补结' if closed else '本周已验证成长达到档位',
               ref, exp=award['exp'], sand=award['sand'], tier=tier)
    if not closed:
        return
    paid_bond = conn.execute('SELECT COALESCE(SUM(bond),0) FROM reward WHERE player=? AND week=?',
                             (player, week)).fetchone()[0]
    if value['bond'] > paid_bond:
        already_closed = cycle['closed_at'] is not None
        kind = 'CompensationBond' if already_closed else 'WeeklyBond'
        credit(conn, player, cycle, rules, kind, f'bond/{value["bond"]}' if already_closed else 'bond',
               now, '宽限期后新证据补足羁绊差额' if already_closed else '按有效行为类别结算羁绊',
               ref, bond=value['bond'] - paid_bond)
    if cycle['closed_at'] is None:
        conn.execute("UPDATE mission SET status='expired' WHERE player=? AND week=? "
                     "AND status IN ('offered','accepted')", (player, week))
        conn.execute('UPDATE cycle SET closed_at=? WHERE player=? AND week=?', (now, player, week))
        activity(conn, player, week, 'CycleClosed', now, '宽限期已结束', ref)


def settle_cycle(conn, player, cycle, grant, now, pool, *, award=True):
    """Pay what the current scores prove and return those proofs.

    With `award` off the stage rewards wait: the caller pays them with
    `award_cycle` once the week's plan is complete.
    """
    rules = json.loads(cycle['rules'])
    rows = missions(conn, player, cycle['week'])
    if now >= cycle['grace_end'] and cycle['closed_at'] is None:
        # A player may first request settlement well after the deadline. Close
        # the known balance first so every subsequently proven delta is audited
        # as compensation, including the first positive bond for a closed week.
        award_cycle(conn, player, cycle, rows, rules, now, grant.publication_id, [])
        cycle = dict(cycle, closed_at=now)
        rows = missions(conn, player, cycle['week'])
    other_crowns = dict(conn.execute(
        'SELECT chart, MAX(stage) FROM crown_milestone WHERE player=? AND week<>? GROUP BY chart',
        (player, cycle['week'])))
    history = histories(grant, rows)
    references = []
    for row in rows.copy():
        status = row['status']
        if status not in ('offered', 'accepted', 'expired'):
            continue
        if status == 'expired' and (not row['pending_evidence'] or row['accepted_at'] is None):
            continue
        unavailable = candidates.invalid_reason(row['spec'], grant)
        if not available(row['spec'], other_crowns):
            unavailable = '该皇冠里程碑已在其他周期确认'
        if now < cycle['end_at']:
            # A practice started at issue already has its baseline. Only one that
            # could not be started is checked against the current scores here.
            if not unavailable and status == 'offered' and row['accepted_at'] is None:
                unavailable = evidence.superseded_reason(row['spec'], grant)
            if unavailable:
                adjust(conn, player, cycle, rows, row, grant, now, pool, unavailable)
                continue
        if row['accepted_at'] is None:
            continue
        moved = json.loads(row['observation'])['publication'] != grant.publication_id
        proof = record_evidence(conn, player, cycle, row, grant, now, unavailable, history, rules)
        if proof:
            complete(conn, player, cycle, rows, row, rules, now, proof)
            references.append(dict(id=proof[0], reference=proof[1]))
        elif moved and status == 'offered' and now < cycle['end_at']:
            # The scores moved without a verifiable play. A goal they already
            # meet can no longer be earned here, so its slot is handed on.
            met = evidence.superseded_reason(row['spec'], grant)
            if met:
                adjust(conn, player, cycle, rows, row, grant, now, pool, met)
    if award:
        award_cycle(conn, player, cycle, rows, rules, now, grant.publication_id, references)
    return references
