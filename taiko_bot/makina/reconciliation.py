"""Consume bounded, verified native publications in sequence under a single ledger transaction."""
from collections import defaultdict
from datetime import datetime, timezone
import json

from . import evidence
from .ledger import encode
from .reason_codes import reason_code


def moment(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


def timestamp(value):
    return value.isoformat() if isinstance(value, datetime) else value


def histories(grant, rows):
    """Fetch one verified chain per distinct pending anchor, projecting only its charts."""
    charts = defaultdict(set)
    for row in rows:
        if row['status'] in ('expired', 'accepted', 'offered') and row['observation'] and row['pending_evidence']:
            anchor = json.loads(row['observation'])
            if grant.sequence > anchor['sequence'] + 1:
                charts[anchor['sequence'], anchor['publication']].add(row['spec']['chart'])
    return {anchor: grant.evidence_series(*anchor, ids) for anchor, ids in charts.items()}


def _observe(conn, player, cycle, row, rule, accepted, previous, current, now, unavailable, resumed):
    pub = current['publication']
    recorded = conn.execute(
        'SELECT 1 FROM evidence_event WHERE player=? AND mission_id=? AND publication=? AND rule_version=?',
        (player, row['id'], pub, rule)).fetchone()
    if recorded:
        return previous, False, None
    outcome = evidence.normalize(row['spec'], accepted, previous, current, moment(row['accepted_at']),
                                 moment(cycle['week']), moment(cycle['end_at']), moment(now), resumed)
    if unavailable:
        outcome = dict(outcome, achieved=False, grade='Unknown', reason=unavailable,
                       reason_code=reason_code(unavailable).value)
    achieved = outcome['achieved'] and outcome['grade'] in ('A', 'B')
    reference = outcome['reference']
    if not isinstance(reference, str):
        reference = encode(reference)
    cursor = conn.execute(
        'INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,achieved,reason,'
        'occurred_at,interval_start,interval_end,observed_at,rule_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (player, cycle['week'], row['id'], pub, reference, outcome['grade'], achieved,
         outcome['reason'], timestamp(outcome.get('occurred_at')), timestamp(outcome.get('interval_start')),
         timestamp(outcome.get('interval_end')), now, rule))
    # Never move the cursor back on a stale or competing receipt.
    anchor = evidence.advance(previous, current) if current['sequence'] > previous['sequence'] else previous
    exhausted = now >= cycle['end_at'] and evidence.window_exhausted(
        row['spec'], accepted, anchor, moment(cycle['end_at']))
    conn.execute('UPDATE mission SET observation=?,grade=?,reason=?,pending_evidence=? WHERE id=?',
                 (encode(anchor), outcome['grade'], outcome['reason'], not exhausted, row['id']))
    proof = (cursor.lastrowid, reference, outcome) if achieved else None
    return anchor, exhausted, proof


def record_evidence(conn, player, cycle, row, grant, now, unavailable, history, rules):
    accepted = json.loads(row['baseline'])
    previous = json.loads(row['observation'])
    resumed = None
    if row['accepted_at'] < cycle['week']:
        # Continued from the player's latest earlier week, which accounts for
        # every play up to its own end.
        resumed = moment(conn.execute('SELECT MAX(end_at) FROM cycle WHERE player=? AND week<?',
                                      (player, cycle['week'])).fetchone()[0])
    key = previous['sequence'], previous['publication']
    if key == (grant.sequence, grant.publication_id):
        return None
    if unavailable:
        # Owner receipts currently carry no effective removal instant.
        unavailable = '无法核实游玩时目标仍有效：' + unavailable
    if key in history and history[key] is not None:
        chart = row['spec']['chart']
        samples = (snapshot[chart] for snapshot in history[key])
    else:
        samples = (evidence.capture(row['spec'], grant),)
        if key in history:
            unavailable = '缺少连续的原生 Publication 历史，仅重新建立观察起点'
    for current in samples:
        previous, exhausted, proof = _observe(conn, player, cycle, row, rules['version'], accepted,
                                             previous, current, now, unavailable, resumed)
        if proof or exhausted:
            return proof
    return None
