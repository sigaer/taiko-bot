"""Account-local progress between displayed batches. Never assign or deliver here."""
import json

from . import policy, publication_recovery
from .batch_storage import _json, _latest, _record
from .outcomes import carry_counter_epochs, observe, settle


def head(db):
    observed, _, consumed = publication_recovery.positions(db)
    if observed and not consumed:
        return observed._asdict()
    return None


def validate(db, latest, snapshot, fingerprint, sequence):
    observed, _, consumed = publication_recovery.positions(db)
    checkpoint = (db.execute('SELECT * FROM publication_head').fetchone()
                  if observed and not consumed else None)
    current = checkpoint or latest
    if current is None:
        return None
    if current['snapshot'] == snapshot:
        if (current['fingerprint'] != fingerprint or
                sequence is not None and current['sequence'] not in (None, sequence)):
            raise ValueError('conflicting publication identity')
    elif ((current['sequence'] is not None and (sequence is None or sequence <= current['sequence']))
          or db.execute('SELECT 1 FROM batches WHERE snapshot=? LIMIT 1', (snapshot,)).fetchone()):
        raise ValueError('superseded publication')
    if consumed:
        # Native callers reconcile against source receipts in catch_up. A
        # standalone writer must also validate the incoming identity first.
        publication_recovery.retire(db)
    return checkpoint


def _interval(store, db, row, previous, current, snapshot, timestamp, sequence):
    excluded = set(json.loads(row['state'])['invalidated'])
    completed = set()
    if previous:
        # A later score correction cannot revoke a proven completion. Late
        # receipts for already expired goals are never new practice evidence.
        reason = ("body #>> '{payload,reason}'" if getattr(db, 'postgres', False)
                  else "json_extract(body,'$.payload.reason')")
        for action, kind in db.execute(
                "SELECT action,type FROM events WHERE batch=? AND (type='GoalAchieved' OR "
                f"(type='GoalSuperseded' AND {reason}='expired_before_delivery'))",
                (row['id'],)):
            if kind == 'GoalAchieved':
                completed.add(action)
            else:
                excluded.add(action)
    sent = [e for e in store._deliveries(db, row['id']) if e['actionId'] not in excluded]
    if not sent:
        return
    material = json.loads(row['material'])
    by_id = {a['actionId']: a for a in material['candidatePool']}
    actions = [dict(by_id[e['actionId']], deliveredAt=e['timestamp']) for e in sent]
    anchor = previous or row
    gap = (max(0, sequence - anchor['sequence'] - 1)
           if sequence is not None and anchor['sequence'] is not None else 0)
    batch = dict(playerId=store.player_id, batchId=row['id'], playerSnapshotId=anchor['snapshot'],
                 deliveredActions=actions, missingPublications=gap)
    after = observe(current, {a['chart_id'] for a in actions}, r3=material.get('policyVersion') == policy.R3)
    for event in settle(batch, json.loads(anchor['baseline']), after, snapshot, timestamp):
        if previous and event['eventType'] == 'GoalSuperseded':
            continue  # Only close once, while retaining subsequent progress and completion.
        if event['actionId'] in completed and event['eventType'] in ('GoalAchieved', 'GoalProgressed'):
            continue
        _record(db, event)


def advance(store, db, latest, previous, current, snapshot, fingerprint, sequence, timestamp):
    """Observe every available interval even when no candidate build is due."""
    if (previous or latest)['snapshot'] == snapshot:
        return
    prior = json.loads((previous or latest)['baseline'])
    for row in db.execute('SELECT * FROM batches WHERE snapshot=?', (latest['snapshot'],)):
        _interval(store, db, row, previous, current, snapshot, timestamp, sequence)
    r3 = json.loads(latest['state']).get('policyVersion') == policy.R3
    baseline = carry_counter_epochs(prior, observe(current, prior.keys(), r3=r3))
    db.execute('INSERT INTO publication_head VALUES(1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
               'sequence=excluded.sequence,snapshot=excluded.snapshot,fingerprint=excluded.fingerprint,'
               'baseline=excluded.baseline',
               (sequence, snapshot, fingerprint, _json(baseline)))
    db.execute('DELETE FROM prepared_pool')


def observe_publication(store, publication, fingerprint, current, timestamp):
    sequence, snapshot = publication['sequence'], publication['commitId']
    with store._transaction(create=True) as db:
        latest = _latest(db)
        if not latest:
            return
        cursor = head(db) or latest
        if cursor['sequence'] is not None and sequence < cursor['sequence']:
            return  # A concurrent observer already passed this interval.
        previous = validate(db, latest, snapshot, fingerprint, sequence)
        advance(store, db, latest, previous, current, snapshot, fingerprint, sequence, timestamp)
