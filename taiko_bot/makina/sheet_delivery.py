"""Freeze delivery inputs and enroll scoped evidence; only QQ acknowledgements create targets."""
from datetime import datetime
import json

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.runtime.request_timing import count
from . import candidates, evidence, first_delivery
from .continuous_targets import active_charts, synchronize
from .ledger import encode


DEFERRED = 'delivery.deferred'


def prepare(grant, batch, action_ids):
    grant.verify()
    ids = set(action_ids)
    cards = [c for c in grant.actions() if c['batchId'] == batch and c['actionId'] in ids]
    if {c['actionId'] for c in cards} != ids:
        raise ValueError('推荐送达清单与当前授权不一致')
    observations = evidence.capture_many(grant, {c['chartId'] for c in cards})
    predicted = [card['actionId'] for card in cards if card.get('readiness') in ('ready_now', 'reasonable_stretch')]
    fact_version, deadlines = (grant._batch.practice_context(batch, predicted)
                               if getattr(grant, '_batch', None) else (None, {}))
    pool = candidates.list_candidates(grant, cards=cards, observations=observations, fact_version=fact_version)
    # Keep the immutable display card, original goal key and settlement predicate byte-for-byte compatible.
    # A repeated delivery does not extend the validity of an earlier prediction.
    for spec in pool:
        action = spec['action']['actionId']
        if action in deadlines:
            spec['predictionUntil'] = deadlines[action]
    if hasattr(grant, 'retain_practice'):
        grant.retain_practice(observations)
    grant.verify()
    return dict(version=1, player=grant.player_id, source=grant.source, binding=grant.binding_observation,
                batch=batch, actions=list(action_ids), publication=grant.publication_id, sequence=grant.sequence,
                pool=pool, observations=observations)


def _pending(conn, grant):
    """The batch store owns the receipts. Keep just holes in the high water
    while a different, concurrently authorized binding is using the account.
    """
    if not getattr(grant, '_batch', None):
        return [], {}
    player = grant.player_id
    after, raw = conn.execute("""SELECT
        (SELECT COALESCE(MAX(delivery),0) FROM practice_delivery_sync WHERE player=?),
        (SELECT value FROM makina_setting WHERE player=? AND name=?)""", (player, player, DEFERRED)).fetchone()
    waiting = json.loads(raw) if raw else {}
    if not waiting:
        return grant._batch.growth_deliveries(after), waiting
    contract = [grant.binding_observation, grant.source]
    deferred = sorted(int(key) for key, value in waiting.items() if value == contract)
    after = max(after, max(map(int, waiting)))
    return grant._batch.growth_deliveries(after, deferred=deferred), waiting


def pending_deliveries(conn, grant):
    return _pending(conn, grant)[0]


def recover(conn, grant, now, *, changes=None):
    """The receipt and its source observations survive an interrupted post-send sync."""
    if getattr(grant, '_batch', None) is None:
        return set()
    added = set()
    receipts, waiting = _pending(conn, grant)
    prior = waiting.copy()
    count("unprocessed_receipts", len(receipts))
    if not receipts:
        return added
    grant.verify()
    from .practice_changes import BaselineReview
    review = BaselineReview(conn, grant, changes)
    active = None
    earliest = None
    for receipt in receipts:
        context = json.loads(receipt['growth'])
        ids = json.loads(receipt['actions'])
        if (context['version'] != 1 or context['player'] != grant.player_id
                or context['batch'] != receipt['batch'] or context['actions'] != ids
                or any(s['action']['actionId'] not in ids for s in context['pool'])):
            raise ValueError('送达回执不完整')
        key = str(receipt['id'])
        if (context['binding'], context['source']) != (grant.binding_observation, grant.source):
            waiting[key] = [context['binding'], context['source']]
            continue
        if waiting.pop(key, None) is not None:
            known = conn.execute('SELECT digest FROM practice_delivery_sync WHERE player=? AND delivery=?',
                                 (grant.player_id, receipt['id'])).fetchone()
            if known:
                if known[0] != digest(context):
                    raise ValueError('送达回执与原记录不一致')
                continue
        start = int(datetime.fromisoformat(receipt['at']).timestamp())
        if start > now:
            raise ValueError('送达时间晚于当前核验时间')
        statuses = candidates.action_statuses(grant, (s.get('action') for s in context['pool']))
        # Delivery already established the shelf and baseline. A temporary
        # outage at ACK recovery must neither erase that contract nor pay it.
        pool = [s for s in context['pool']
                if candidates.invalid_reason(s, grant, statuses) in (None, candidates.UNCERTAIN_SHELF)]
        if active is None:
            active = active_charts(conn, grant)
        added.update(synchronize(conn, grant, pool, start, baselines=context['observations'],
                                 delivery=receipt['id'], review=review, active=active))
        conn.execute('INSERT INTO practice_delivery_sync VALUES(?,?,?,?,?)',
                     (grant.player_id, receipt['id'], digest(context), 'synchronized', now))
        if pool:
            earliest = receipt['id'] if earliest is None else min(earliest, receipt['id'])
    if earliest is not None:
        first_delivery.refresh(conn, grant.player_id, received=earliest)
    if waiting != prior:
        if waiting:
            conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                         'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                         (grant.player_id, DEFERRED, encode(waiting), now))
        else:
            conn.execute('DELETE FROM makina_setting WHERE player=? AND name=?', (grant.player_id, DEFERRED))
    grant.verify()
    return added
