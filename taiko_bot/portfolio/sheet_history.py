"""The last acknowledged Bot sheet, independently of generated batches or Makina pages."""
import json
from collections import Counter

from .recap import recap
from . import store_queries


def save(db, batch, ids, timestamp, growth=None):
    if not getattr(db, 'postgres', False):
        db.execute('CREATE TABLE IF NOT EXISTS bot_sheet_delivery ('
                   'id INTEGER PRIMARY KEY, batch TEXT NOT NULL, actions TEXT NOT NULL, at TEXT NOT NULL)')
        if 'growth' not in {r[1] for r in db.execute('PRAGMA table_info(bot_sheet_delivery)')}:
            db.execute('ALTER TABLE bot_sheet_delivery ADD COLUMN growth TEXT')
        for operation in ('UPDATE', 'DELETE'):
            db.execute(f'CREATE TRIGGER IF NOT EXISTS bot_sheet_delivery_no_{operation} '
                       f'BEFORE {operation} ON bot_sheet_delivery '
                       "BEGIN SELECT RAISE(ABORT,'immutable Bot sheet delivery'); END")
    values = batch, json.dumps(list(ids)), timestamp, json.dumps(growth) if growth is not None else None
    if getattr(db, 'postgres', False):
        # Existing delivery IDs are foreign references in the growth ledger.
        # The batch writer holds this player's transaction-scoped lock.
        db.execute('INSERT INTO bot_sheet_delivery(id,batch,actions,at,growth) '
                   'SELECT COALESCE(MAX(id),0)+1,?,?,?,? FROM bot_sheet_delivery', values)
    else:
        db.execute('INSERT INTO bot_sheet_delivery(batch,actions,at,growth) VALUES(?,?,?,?)', values)



def receipt(db, *, growth=False):
    if not store_queries.ready(db, 'bot_sheet_delivery'):
        return None
    fields = 'id,batch,actions,at'
    if growth:
        fields += ',growth' if store_queries.has_growth(db) else ',NULL AS growth'
    row = db.execute(f'SELECT {fields} FROM bot_sheet_delivery ORDER BY id DESC LIMIT 1').fetchone()
    return dict(row) if row else None


def held(db):
    delivery = receipt(db)
    if delivery is None:
        return None
    ids = json.loads(delivery['actions'])
    # Material can contain thousands of candidates. Return only acknowledged actions.
    rows = store_queries.choices(db, delivery['batch'], ids)
    actions = {}
    for (value,) in rows:
        action = json.loads(value)
        actions[action['actionId']] = action
    if any(key not in actions for key in ids):
        raise ValueError('acknowledged sheet has missing candidates')
    # The receipt is the authority for the actual sheet size. Later rotations
    # on the same batch may have entirely different saved preferences.
    counts = Counter(actions[key]['module'] for key in ids)
    return dict(batchId=delivery['batch'], displayActions=[actions[key] for key in ids], displayLimits=dict(counts))


def last(db):
    if store_queries.ready(db, 'bot_sheet_delivery'):
        row = db.execute('SELECT batch,actions,at FROM bot_sheet_delivery ORDER BY id DESC LIMIT 1').fetchone()
        if row:
            return row['batch'], json.loads(row['actions']), row['at']
    # Older receipts only establish one acknowledged timestamp group. Do not
    # infer that every assigned/generated action was ever sent to the player.
    row = db.execute(f"SELECT batch,{store_queries.timestamp(db)} AS at FROM events "
                     "WHERE type='RecommendationDelivered' ORDER BY rowid DESC LIMIT 1").fetchone()
    if row:
        ids = [r[0] for r in db.execute("SELECT action FROM events WHERE batch=? AND type='RecommendationDelivered' "
                    f"AND {store_queries.timestamp(db)}=? ORDER BY rowid", (row['batch'], row['at']))]
        return row['batch'], ids, row['at']
    return None


def summarize(db, player, current, publication, timestamp, eligible):
    delivery = last(db)
    if delivery is None:
        return []
    batch_id, ids, sent_at = delivery
    row = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
    if row is None:
        return []
    material = json.loads(row['material'])
    pool = {a['actionId']: a for a in material['candidatePool']}
    invalidated = set(json.loads(row['state'])['invalidated'])
    actions = [dict(pool[key], deliveredAt=sent_at) for key in ids if key in pool]
    valid = [a for a in actions if a['actionId'] not in invalidated and a['chart_id'] in eligible]
    evidence = dict(playerId=player, batchId=batch_id, playerSnapshotId=row['snapshot'], deliveredActions=valid,
                    policyVersion=material.get('policyVersion'))
    outcomes = {r['action']['actionId']: r for r in recap(evidence, json.loads(row['baseline']), current, publication, timestamp)}
    return [outcomes.get(a['actionId'], dict(action=a, state='pending' if a in valid else 'unavailable', progress=None))
            for a in actions]
